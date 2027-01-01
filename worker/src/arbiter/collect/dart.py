"""전자공시(DART)에서 정기보고서의 재무제표를 받는다. 받은 파일을 그대로 남긴다.

재무제표 API는 마지막 정정본의 값만 준다. 과거에 정정된 값이 섞이면 그때는 알 수 없던 값을 쓰게 된다.
그래서 정정 전 보고서까지 접수번호마다 XBRL 파일을 따로 받는다. 부르는 방법은 TRACER의 공시 코드를 옮겨 와 줄인 것이다.

raw/dart/corps.json                   종목코드와 회사 고유번호
raw/dart/<종목코드>/filings.json      정기보고서 목록 (정정 포함)
raw/dart/<종목코드>/<접수번호>.zip    XBRL
"""

from __future__ import annotations

import datetime as dt
import io
import json
import os
import re
import threading
import time
import zipfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import httpx

from arbiter.collect.public_data import CollectError, DailyLimitReached
from arbiter.settings import RAW, load_config, redact, secret

FOLDER = RAW / "dart"
NO_DATA = {"013", "014"}
LIMIT = {"020"}
REPORT_CODE = {"사업보고서": "11011", "반기보고서": "11012"}
NAME = re.compile(r"(사업보고서|반기보고서|분기보고서)\s*\((\d{4})\.(\d{2})\)")


class NoFiling(CollectError):
    """요청은 맞지만 그 보고서에는 자료가 없다."""


class Dart:
    def __init__(self, transport: httpx.BaseTransport | None = None, sleep: Callable[[float], None] = time.sleep):
        self.cfg = load_config("sources.yaml")["dart"]
        self.http = httpx.Client(timeout=90, transport=transport)
        self.sleep, self.calls, self.received, self._next, self._lock = sleep, 0, 0, 0.0, threading.Lock()

    def get(self, name: str, **params) -> bytes:
        """받은 그대로의 바이트. 주소에 인증키가 들어가므로 오류 문구에는 주소를 넣지 않는다."""
        problem = ""
        for attempt in range(4):
            if attempt:
                self.sleep(2**attempt)
            self._wait()
            try:
                reply = self.http.get(f"{self.cfg['base_url']}/{name}",
                                      params={"crtfc_key": secret("DART_API_KEY"), **params})
            except httpx.HTTPError as exc:
                problem = type(exc).__name__
                continue
            if reply.status_code != 200:
                problem = f"HTTP {reply.status_code}"
                continue
            status, message = _status(reply.content)
            if status == "000":
                return reply.content
            if status in NO_DATA:
                raise NoFiling(f"{name}: 자료 없음")
            if status in LIMIT:
                raise DailyLimitReached("하루 호출 한도를 넘었습니다")
            problem = f"{status} {redact(message)[:100]}"
            if status not in ("깨짐", "800", "900"):
                break
        raise CollectError(f"{name}: {problem}")

    def _wait(self) -> None:
        with self._lock:
            if self.calls >= self.cfg["daily_call_limit"]:
                raise DailyLimitReached("설정한 하루 호출 수에 닿았습니다")
            self.calls += 1
            now = time.monotonic()
            turn = max(now, self._next)
            self._next = turn + self.cfg["pause_seconds"]
        if turn > now:
            self.sleep(turn - now)


def _status(body: bytes) -> tuple[str, str]:
    """성공하면 zip이나 JSON이, 실패하면 상태 번호가 든 XML이나 JSON이 온다."""
    if body[:2] == b"PK":
        try:
            return ("000", "") if zipfile.ZipFile(io.BytesIO(body)).testzip() is None else ("깨짐", "")
        except zipfile.BadZipFile:
            return "깨짐", ""
    text = body.decode("utf-8", errors="replace")
    try:
        data = json.loads(text)
        return str(data["status"]), str(data.get("message", ""))
    except (ValueError, KeyError, TypeError):
        found = re.search(r"<status>(\d+)</status>", text)
        said = re.search(r"<message>(.*?)</message>", text)
        return (found.group(1), said.group(1) if said else "") if found else ("깨짐", "")


def _write(path: Path, body: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(body)
    os.replace(tmp, path)


def corps(dart: Dart, folder: Path = FOLDER) -> dict[str, str]:
    """종목코드마다 회사 고유번호. 상장폐지된 회사도 들어 있다."""
    path = folder / "corps.json"
    if not path.exists():
        with zipfile.ZipFile(io.BytesIO(dart.get("corpCode.xml"))) as z:
            text = z.read(z.namelist()[0]).decode("utf-8")
        rows = re.findall(r"<corp_code>\s*(\d+)\s*</corp_code>.*?<stock_code>\s*(\w{6})\s*</stock_code>.*?"
                          r"<modify_date>\s*(\d+)\s*</modify_date>", _only_listed(text), flags=re.S)
        found: dict[str, tuple[str, str]] = {}
        for corp, stock, changed in rows:  # 한 종목코드를 두 회사가 썼으면 나중에 고쳐진 쪽을 쓴다
            if stock not in found or changed > found[stock][1]:
                found[stock] = (corp, changed)
        _write(path, json.dumps({k: v[0] for k, v in sorted(found.items())}, indent=0).encode())
    return json.loads(path.read_text(encoding="utf-8"))


def _only_listed(text: str) -> str:
    rows = re.findall(r"<list>.*?</list>", text, flags=re.S)
    return "\n".join(r for r in rows if re.search(r"<stock_code>\s*\w{6}\s*</stock_code>", r))


def filings(dart: Dart, stock: str, corp: str, folder: Path = FOLDER) -> list[dict]:
    """기간 안에 낸 정기보고서. 정정 전 것도 모두 받는다."""
    path = folder / stock / "filings.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    rows, page, pages = [], 1, 1
    while page <= pages:
        try:
            data = json.loads(dart.get("list.json", corp_code=corp, bgn_de=dart.cfg["first_date"].replace("-", ""),
                                       end_de=dart.cfg["last_date"].replace("-", ""), last_reprt_at="N",
                                       pblntf_ty="A", page_no=page, page_count=100))
        except NoFiling:
            break
        rows += [r | {"stock": stock} for r in data["list"] if NAME.search(r["report_nm"])]
        pages, page = int(data["total_page"]), page + 1
    rows.sort(key=lambda r: r["rcept_no"])
    _write(path, json.dumps(rows, ensure_ascii=False, indent=0).encode())
    return rows


def report_code(name: str) -> str:
    """보고서 종류의 번호. 분기보고서는 1분기와 3분기의 번호가 달라, 결산월을 모르면 달로 가린다."""
    kind, _, month = NAME.search(name).groups()  # type: ignore[union-attr]
    return REPORT_CODE.get(kind) or ("11013" if month in ("03", "06") else "11014")


def _one(dart: Dart, row: dict, folder: Path) -> str:
    path = folder / row["stock"] / f"{row['rcept_no']}.zip"
    if "첨부" in row["report_nm"]:  # 첨부만 바꾼 정정에는 재무제표가 없다
        return "없음"
    none = path.with_suffix(".none")
    if path.exists() or none.exists():
        return "있음"
    try:
        body = dart.get("fnlttXbrl.xml", rcept_no=row["rcept_no"], reprt_code=report_code(row["report_nm"]))
    except NoFiling:
        _write(none, b"")
        return "없음"
    _write(path, body)
    with dart._lock:
        dart.received += len(body)
        if dart.received > dart.cfg["max_mb"] * 1e6:
            raise DailyLimitReached(f"정해 둔 {dart.cfg['max_mb']}MB를 받았습니다")
    return "받음"


def run(stocks: list[str], dart: Dart | None = None, folder: Path = FOLDER, log: Callable[[str], None] = print) -> dict:
    """목록을 먼저 받고 파일을 받는다. 멈췄다가 다시 돌리면 남은 것만 받는다."""
    dart = dart or Dart()
    known = corps(dart, folder)
    out = {"companies": 0, "unknown": [s for s in stocks if s not in known], "filings": 0, "받음": 0, "없음": 0, "있음": 0,
           "failed": [], "stopped": ""}
    with ThreadPoolExecutor(dart.cfg["together"]) as pool:
        try:
            rows: list[dict] = []
            for found in pool.map(lambda s: filings(dart, s, known[s], folder), [s for s in stocks if s in known]):
                out["companies"] += 1
                rows += found
            out["filings"] = len(rows)
            log(f"{dt.datetime.now():%H:%M} 회사 {out['companies']}곳, 정기보고서 {len(rows)}건")
            jobs = {pool.submit(_one, dart, r, folder): r for r in rows}
            for n, job in enumerate(as_completed(jobs), 1):
                try:
                    out[job.result()] += 1
                except CollectError as exc:
                    out["failed"].append(f"{jobs[job]['stock']} {jobs[job]['rcept_no']}: {exc}")
                if n % 500 == 0 or n == len(rows):
                    log(f"{dt.datetime.now():%H:%M} {n}/{len(rows)}, 호출 {dart.calls}번, "
                        f"{dart.received / 1e6:.0f}MB, 실패 {len(out['failed'])}건")
        except DailyLimitReached as exc:
            out["stopped"] = str(exc)
            pool.shutdown(cancel_futures=True)
    return out


def universe_stocks() -> list[str]:
    """2020~2025년에 한 해라도 시가총액 상위 300종목에 든 회사."""
    from arbiter.contracts import Universe
    from arbiter.engine.panel import universe_by_year
    from arbiter.market.store import load_clean

    return sorted({c for codes in universe_by_year(load_clean("stock").prices, Universe()).values() for c in codes})
