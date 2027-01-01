"""한국투자증권 오픈API에서 종목별 투자자 매매동향(일별)과 업종 분류를 받는다. 조회만 한다.

실전 계좌의 키를 쓰므로 시세 조회 주소(quotations) 말고는 부를 수 없게 막았다. 주문과 잔고는 이 프로그램에 없다.
접근토큰은 메모리에만 둔다. 여기서는 봉인 구간(2026년~)의 날짜는 묻지 않고, 답에 섞여 오는 지금 시세는 저장하지 않는다.
받은 원값은 이 컴퓨터에만 두고 저장소에 내보내지 않는다. 시장 상태 탭의 2026년 수급은 market_now가 따로 받는다.

raw/kis/flows/<종목코드>.parquet   날마다 투자자별로 사고판 수량과 금액
raw/kis/stocks.json               표준산업분류
"""

from __future__ import annotations

import datetime as dt
import json
import os
import time
from collections.abc import Callable
from pathlib import Path

import httpx
import polars as pl

from arbiter.collect.public_data import CollectError
from arbiter.settings import RAW, load_config, redact, secret

FOLDER = RAW / "kis"
TOO_FAST, OLD_TOKEN = "EGW00201", {"EGW00121", "EGW00123"}
STOCK_INFO = {"name": "prdt_abrv_name", "industry_code": "std_idst_clsf_cd", "industry": "std_idst_clsf_cd_name"}


class NotAllowed(PermissionError):
    pass


class Kis:
    def __init__(self, transport: httpx.BaseTransport | None = None, sleep: Callable[[float], None] = time.sleep):
        self.cfg = load_config("sources.yaml")["kis"]
        self.http = httpx.Client(timeout=30, transport=transport)
        self.sleep, self.calls, self.refused, self._token = sleep, 0, 0, ""

    def _login(self) -> None:
        """토큰은 1분에 한 번만 준다. 6시간 안에 다시 물으면 같은 토큰을 준다."""
        for wait in (0, 61, 61):
            self.sleep(wait)
            try:
                reply = self.http.post(f"{self.cfg['base_url']}/oauth2/tokenP", json={
                    "grant_type": "client_credentials", "appkey": secret("KIS_APP_KEY"),
                    "appsecret": secret("KIS_APP_SECRET")}).json()
            except (httpx.HTTPError, ValueError) as exc:
                problem = type(exc).__name__
                continue
            if "access_token" in reply:
                self._token = reply["access_token"]
                return
            problem = str(reply.get("error_code"))
        raise CollectError(f"접근토큰을 받지 못했습니다: {problem}")

    def get(self, name: str, tr_id: str, **params) -> dict:
        """오류 문구에는 주소와 머리말을 넣지 않는다. 너무 빨리 부른 것은 잠깐 쉬고 다시 부른다."""
        path = self.cfg["paths"].get(name, "")
        if "/quotations/" not in path or ".." in path:
            raise NotAllowed(f"{name}: 시세 조회 주소만 부를 수 있습니다")
        problem, failed, fast = "", 0, 0
        while failed < 4 and fast < 60:
            if not self._token:
                self._login()
            self.calls += 1
            self.sleep(self.cfg["pause_seconds"])
            try:
                body = self.http.get(self.cfg["base_url"] + path, params=params, headers={
                    "authorization": f"Bearer {self._token}", "appkey": secret("KIS_APP_KEY"),
                    "appsecret": secret("KIS_APP_SECRET"), "tr_id": tr_id, "custtype": "P"}).json()
            except (httpx.HTTPError, ValueError) as exc:
                problem, failed = type(exc).__name__, failed + 1
                self.sleep(2**failed)
                continue
            code = str(body.get("msg_cd"))
            if body.get("rt_cd") == "0":
                return body
            if code == TOO_FAST:
                self.refused, fast, problem = self.refused + 1, fast + 1, code
                self.sleep(self.cfg["retry_seconds"])
                continue
            if code in OLD_TOKEN:
                self._token = ""
            problem, failed = f"{code} {redact(str(body.get('msg1', '')).strip())[:100]}", failed + 1
            self.sleep(2**failed)
        raise CollectError(f"{name}: {problem}")


def _save(path: Path, write: Callable[[Path], object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    write(tmp)
    os.replace(tmp, path)


def flows(kis: Kis, stock: str, first: dt.date, last: dt.date) -> pl.DataFrame:
    """뒤에서 앞으로 30거래일씩 받는다. 정한 기간 밖의 날은 버린다."""
    if last > dt.date.fromisoformat(kis.cfg["last_date"]):
        raise NotAllowed("봉인 구간의 수급은 받지 않습니다")
    got: dict[str, dict] = {}
    ask, low, high = last, f"{first:%Y%m%d}", f"{last:%Y%m%d}"
    while ask >= first:
        body = kis.get("investor_flow", "FHPTJ04160001", FID_COND_MRKT_DIV_CODE="J", FID_INPUT_ISCD=stock,
                       FID_INPUT_DATE_1=f"{ask:%Y%m%d}", FID_ORG_ADJ_PRC="", FID_ETC_CLS_CODE="")
        rows = {r["stck_bsop_date"]: r for r in body.get("output2") or [] if r.get("stck_bsop_date")}
        got |= {day: r for day, r in rows.items() if low <= day <= high}
        if not rows or (oldest := dt.datetime.strptime(min(rows), "%Y%m%d").date()) > ask:
            break
        ask = oldest - dt.timedelta(1)
    return pl.DataFrame([got[d] for d in sorted(got)], infer_schema_length=None)


def spans(folder: Path | None = None) -> dict[str, tuple[dt.date, dt.date]]:
    """2020~2025년에 한 해라도 시가총액 상위에 든 회사와, 시세가 있는 첫날과 마지막 날. 폐지된 회사도 들어 있다."""
    from arbiter.collect.dart import universe_stocks
    from arbiter.market.store import load_clean

    prices = load_clean("stock", **({"folder": folder} if folder else {})).prices
    days = prices.filter(pl.col("code").is_in(universe_stocks())).group_by("code").agg(
        pl.col("date").min().alias("first"), pl.col("date").max().alias("last"))
    return {code: (first, last) for code, first, last in days.sort("code").iter_rows()}


def run(wanted: dict[str, tuple[dt.date, dt.date]], kis: Kis | None = None, folder: Path = FOLDER,
        log: Callable[[str], None] = print) -> dict:
    """종목마다 파일 하나로 남긴다. 멈췄다가 다시 돌리면 남은 종목만 받는다."""
    kis = kis or Kis()
    path = folder / "stocks.json"
    info = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    out: dict = {"stocks": 0, "rows": 0, "empty": [], "failed": []}
    began = time.monotonic()
    for n, (stock, (first, last)) in enumerate(wanted.items(), 1):
        target = folder / "flows" / f"{stock}.parquet"
        try:
            if stock not in info:
                body = kis.get("stock_info", "CTPF1002R", PRDT_TYPE_CD="300", PDNO=stock).get("output") or {}
                info[stock] = {k: str(body.get(v, "")).strip() for k, v in STOCK_INFO.items()}
                text = json.dumps(dict(sorted(info.items())), ensure_ascii=False, indent=0)
                _save(path, lambda tmp, text=text: tmp.write_text(text, encoding="utf-8"))
            if not target.exists():
                table = flows(kis, stock, first, last)
                if table.is_empty():
                    out["empty"].append(stock)
                    continue
                _save(target, table.write_parquet)
                out["rows"] += table.height
            out["stocks"] += 1
        except CollectError as exc:
            out["failed"].append(f"{stock} {exc}")
        if n % 20 == 0 or n == len(wanted):
            log(f"{dt.datetime.now():%H:%M} {n}/{len(wanted)}종목, 호출 {kis.calls}번(빨라서 막힌 것 {kis.refused}번), "
                f"{(time.monotonic() - began) / 60:.0f}분, 실패 {len(out['failed'])}개")
    return out
