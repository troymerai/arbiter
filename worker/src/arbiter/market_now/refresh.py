"""시장 상태 화면을 새로 만든다. 매일 수집이 끝난 뒤에 돌고, 손으로는 arbiter-collect market으로 부른다."""

from __future__ import annotations

from collections.abc import Callable

import psycopg

from arbiter.beats import beat
from arbiter.collect.kis import Kis
from arbiter.collect.public_data import CollectError
from arbiter.contracts import MarketPage
from arbiter.market_now import collect, data, page
from arbiter.settings import load_config, pg_dsn, secret
from arbiter.subscribers import market_text, tell_market


def is_news(before: dict, now: MarketPage) -> bool:
    """국면이 바뀌었거나 공포·탐욕이 극단으로 들어간 날. 같은 상태가 이어지면 아니다."""
    entered = now.mood.text.startswith("극단적") and before["mood"]["text"] != now.mood.text
    return entered or before["state"] != now.state


def refresh(log: Callable[[str], None] = print, *, again: bool = True,
            tell: Callable[[psycopg.Connection, str, bool], object] = tell_market) -> list[str]:
    """문제를 돌려준다. 수급을 다 받지 못해도 나머지로 화면을 만든다. again이 거짓이면 이미 만든 날은 건너뛴다."""
    day, problems = data.last_day(), []
    have_key = bool(secret("KIS_APP_KEY"))  # 수급은 키가 있는 사람만 쓴다. 없으면 그 칸만 비운다
    with psycopg.connect(pg_dsn(), autocommit=True, connect_timeout=5) as conn:
        if conn.execute("SELECT to_regclass('market_pages')").fetchone()[0] is None:
            log("시장 상태 표가 아직 없습니다. 웹을 다시 켜면 생깁니다")
            return []
        done = conn.execute("SELECT flows IS NOT NULL, page->'heat' IS NOT NULL FROM market_pages WHERE as_of = %s",
                            (day,)).fetchone()
        if done and done[1] and (done[0] or not have_key) and not again:  # 히트맵이 생기기 전의 화면은 다시 만든다
            return []
        for ask in (lambda: collect.gauges(day), collect.stress):
            try:
                ask()
            except CollectError as exc:
                problems.append(str(exc))
        if have_key:
            kis, cfg, now = Kis(), load_config("market_now.yaml"), data.load(day)
            problems += collect.run(day, data.flow_etfs(now.etfs, cfg["etf"]), kis, log=log, again=again)
            problems += collect.industries(data.heat_stocks(now.stocks, cfg["heat"]["count"])["code"].to_list(), kis)
        now = data.load(day)
        made = page.build(now, conn)
        flows = page.build_flows(now, made)
        before = conn.execute("SELECT page FROM market_pages WHERE as_of < %s ORDER BY as_of DESC LIMIT 1",
                              (day,)).fetchone()
        page.store(conn, made, flows)
        if flows is None and have_key:
            problems.append(f"{day} 수급이 아직 오지 않아 비워 두었습니다")
        if before and not done:  # 같은 날을 다시 만들 때는 또 알리지 않는다
            tell(conn, market_text(made, before[0]), is_news(before[0], made))
        said = f"{day} 기준 {made.state}, 공포·탐욕 지수 {made.mood.score}"
        beat("market", "; ".join([said, *problems[:3]]), ok=not problems, conn=conn)
        log(said)
    return problems
