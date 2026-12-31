"""매일 수집. 빠진 거래일을 채우고, 새 시세가 있으면 백테스트용 시세를 다시 만든다.

공공데이터의 하루 치 시세는 보통 다음 영업일 오후에 올라온다. 그래서 오늘 치가 없는 것은 실패가 아니라 대기다.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable

import httpx
import psycopg

from arbiter.collect import backfill
from arbiter.collect.public_data import DayResult
from arbiter.settings import load_config, pg_dsn, redact, secret

RECHECK_DAYS = 10
LATE_WEEKDAYS = 4  # 평일이 이만큼 지나도 시세가 없으면 알린다


class CollectLog:
    """collect_log 표에 남긴다. DB가 꺼져 있어도 수집은 계속한다."""

    def __init__(self, dsn: str | None = None):
        self.conn = None
        try:
            self.conn = psycopg.connect(dsn or pg_dsn(), autocommit=True, connect_timeout=5)
            self.conn.execute("SELECT 1 FROM collect_log LIMIT 1")
        except psycopg.Error as exc:
            self.close()
            print(f"수집 기록을 DB에 남기지 못합니다: {type(exc).__name__}", flush=True)

    def __call__(self, result: DayResult | None, dataset: str, day: dt.date, status: str) -> None:
        if self.conn is None or (result is not None and result.rows < 0):  # -1은 이미 받아 둔 파일
            return
        known = status in ("ok", "empty")
        self.conn.execute(
            "INSERT INTO collect_log (dataset, day, rows, status, message) VALUES (%s, %s, %s, %s, %s)",
            (dataset, day, result.rows if result else None, status if known else "failed",
             None if known else redact(status)[:500]))

    def close(self) -> None:
        if self.conn is not None:
            self.conn.close()
            self.conn = None


def notify(text: str) -> bool:
    """디스코드 주소가 있을 때만 알린다. 실패해도 수집 결과는 바뀌지 않는다."""
    url = secret("DISCORD_WEBHOOK_URL")
    if not url:
        return False
    try:
        return httpx.post(url, json={"content": text[:1800]}, timeout=20).is_success
    except httpx.HTTPError:
        return False


def problems(report: dict, today: dt.date) -> list[str]:
    found = list(report["failed"])
    if report["stopped"]:
        found.append("하루 호출 한도에 닿아 멈췄습니다. 다음 실행이 이어서 받습니다")
    late = [d for d in report["pending"] if len(backfill.weekdays(dt.date.fromisoformat(d), today)) > LATE_WEEKDAYS]
    if late:
        found.append(f"{late[0]}부터 {len(late)}일 치 시세가 아직 올라오지 않았습니다")
    return found


def rebuild_prices(today: dt.date) -> str:
    from arbiter.collect.ecos import update_cd91
    from arbiter.market.checks import run_checks
    from arbiter.market.clean import build_all

    update_cd91(today)
    version = build_all()["version"]
    checked = run_checks()
    if not checked["ok"]:
        raise RuntimeError("; ".join(map(str, checked["problems"]))[:300])
    return version


def run_daily(
    today: dt.date | None = None, *, log: Callable[[str], None] = lambda m: print(m, flush=True),
    api=None, recorder=None, rebuild: Callable[[dt.date], str] = rebuild_prices,
) -> int:
    today = today or dt.date.today()
    first = dt.date.fromisoformat(load_config("sources.yaml")["data_go_kr"]["first_date"])
    recorder = recorder or CollectLog()
    try:
        report = backfill.run(first, today, api=api, log=log, record=recorder,
                              recheck_from=today - dt.timedelta(RECHECK_DAYS))
    finally:
        recorder.close()
    found = problems(report, today)
    log(f"새로 받은 날 {report['saved_days']}일, 휴장 {report['closed']}일, "
        f"아직 안 올라온 날 {len(report['pending'])}일, 호출 {report['calls']}번")
    if report["saved_days"]:
        try:
            log(f"시세 판: {rebuild(today)}")
        except Exception as exc:  # 만들다 실패해도 받은 원본은 남아 있다
            found.append(f"시세를 다시 만들지 못했습니다: {type(exc).__name__} {redact(str(exc))[:200]}")
    if not secret("KIWOOM_APP_KEY"):
        log("키움 키가 없어 수급은 건너뜁니다")
    for line in found:
        log(f"문제: {line}")
    if found:
        notify("ARBITER 수집 문제\n" + "\n".join(found[:10]))
    return 1 if found else 0
