"""시장 상태 탭에 쓸 수급을 한국투자증권에서 받는다. 조회만 한다.

market_now/index_flows.parquet   지수와 업종의 날짜별 순매수 (원)
market_now/etf_flows.parquet     ETF의 날짜별 순매수 (원)
market_now/gauges.parquet        공포·탐욕 지수에 쓸 변동성지수, 채권지수, 시장금리
market_now/abroad.parquet        미국 금융 스트레스 지수
market_now/industries.json       종목의 업종 이름

한국투자증권 약관(고객) 제5조 3항은 받은 시세를 제3자에게 주지 못하게 한다. 지금은 이 컴퓨터에서만 보므로 모든 계정에 보이고,
밖에서 쓸 수 있게 올리기 전에 가려야 한다(docs/deploy.md). 전략 검증에 쓰는 raw/kis와 섞지 않는다.
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Callable
from pathlib import Path

import httpx
import polars as pl

from arbiter.collect.kis import Kis, _save
from arbiter.collect.public_data import CollectError, parse_body
from arbiter.settings import DATA, load_config, redact, secret

FOLDER = DATA / "market_now"
WHO = {"foreign": "frgn_ntby_tr_pbmn", "institution": "orgn_ntby_tr_pbmn", "person": "prsn_ntby_tr_pbmn"}
GIVE_UP = 3  # 잇달아 이만큼 실패하면 나머지는 묻지 않는다
MILLION = 1e6  # 금액은 백만 원 단위로 온다


def empty_flows() -> pl.DataFrame:
    return pl.DataFrame(schema={"date": pl.Date, "code": pl.String, **dict.fromkeys(WHO, pl.Float64)})


def _rows(code: str, found: list[dict], first: dt.date) -> pl.DataFrame:
    keep = {r["stck_bsop_date"]: r for r in found if r.get("stck_bsop_date", "") >= f"{first:%Y%m%d}"}
    return pl.DataFrame(
        {"date": [dt.datetime.strptime(d, "%Y%m%d").date() for d in keep], "code": [code] * len(keep),
         **{who: [float(r[field]) * MILLION for r in keep.values()] for who, field in WHO.items()}},
        schema=empty_flows().schema)


def index_flow(kis: Kis, code: str, market: str, day: dt.date, first: dt.date) -> pl.DataFrame:
    """지수나 업종 하나. 한 번에 300거래일이 온다."""
    asked = f"{day:%Y%m%d}"
    body = kis.get("index_flow", "FHPTJ04040000", FID_COND_MRKT_DIV_CODE="U", FID_INPUT_ISCD=code, FID_INPUT_DATE_1=asked,
                   FID_INPUT_ISCD_1=market, FID_INPUT_DATE_2=asked, FID_INPUT_ISCD_2=code)
    return _rows(code, body.get("output") or [], first)


def etf_flow(kis: Kis, code: str, day: dt.date, first: dt.date) -> pl.DataFrame:
    """ETF 하나. 한 번에 30거래일이 온다."""
    body = kis.get("investor_flow", "FHPTJ04160001", FID_COND_MRKT_DIV_CODE="J", FID_INPUT_ISCD=code,
                   FID_INPUT_DATE_1=f"{day:%Y%m%d}", FID_ORG_ADJ_PRC="", FID_ETC_CLS_CODE="")
    return _rows(code, body.get("output2") or [], first)


def merge(path: Path, new: list[pl.DataFrame]) -> int:
    """받은 날은 새 값으로 바꾸고, 전에 받아 둔 날은 남긴다."""
    table = pl.concat([*([pl.read_parquet(path)] if path.exists() else []), *new])
    table = table.unique(["code", "date"], keep="last", maintain_order=True).sort("code", "date")
    _save(path, table.write_parquet)
    return table.height


def run(day: dt.date, etfs: list[str], kis: Kis | None = None, folder: Path = FOLDER,
        log: Callable[[str], None] = print, again: bool = True) -> list[str]:
    """실패한 것의 이름을 돌려준다. 하나가 실패해도 나머지는 받는다. again이 거짓이면 그날 것이 있는 코드는 건너뛴다."""
    cfg = load_config("market_now.yaml")
    first, kis, failed = dt.date.fromisoformat(cfg["flows_from"]), kis or Kis(), []
    codes = [(code, market) for code, market, *_ in cfg["indexes"].values()]
    codes += [(code, cfg["indexes"][name][1]) for name, sectors in cfg["sectors"].items() for code in sectors]
    if not again:
        have = {name: set(pl.read_parquet(p).filter(pl.col("date") == day)["code"]) if (
            p := folder / f"{name}.parquet").exists() else set() for name in ("index_flows", "etf_flows")}
        codes = [x for x in codes if x[0] not in have["index_flows"]]
        etfs = [x for x in etfs if x not in have["etf_flows"]]
    jobs = {"index_flows": [lambda c=c, m=m: index_flow(kis, c, m, day, first) for c, m in codes],
            "etf_flows": [lambda c=c: etf_flow(kis, c, day, first) for c in etfs]}
    for name, asks in jobs.items():
        got, wrong = [], 0
        for ask in asks:
            try:
                got.append(ask())
                wrong = 0
            except CollectError as exc:
                failed.append(f"{name} {exc}")
                wrong += 1
            if wrong == GIVE_UP:  # 서버가 멈춘 것이다. 하나마다 기다리면 몇 시간이 걸린다
                break
        if got:
            log(f"{name}: {len(got)}개, 모두 {merge(folder / f'{name}.parquet', got)}줄, 호출 {kis.calls}번")
    return failed


def gauges(last: dt.date, folder: Path = FOLDER, client: httpx.Client | None = None) -> int:
    """공포·탐욕 지수에 쓸 변동성지수, 채권지수, 시장금리를 정한 날부터 다시 받는다. 부르는 횟수는 네 번이다."""
    cfg, sources = load_config("market_now.yaml")["gauges"], load_config("sources.yaml")
    client, first, parts = client or httpx.Client(timeout=90), dt.date.fromisoformat(cfg["first"]), []
    for name, (path, title, field) in cfg["public"].items():
        rows, total = _public(client, sources["data_go_kr"], path, title, first, last)
        found = {r["basDt"]: float(r[field]) for r in rows if r["idxNm"] == title}
        if len(rows) < total or not found:
            raise CollectError(f"{name}: 전체 {total}행 중 {len(rows)}행만 왔습니다")
        parts.append(_line(name, found))
    for name, (stat, item) in cfg["rates"].items():
        found = {r["TIME"]: float(r["DATA_VALUE"]) for r in _bank(client, sources["ecos"], stat, item, first, last)}
        parts.append(_line(name, found))
    table = pl.concat(parts).sort("name", "date")
    _save(folder / "gauges.parquet", table.write_parquet)
    return table.height


def industries(codes: list[str], kis: Kis, folder: Path = FOLDER) -> list[str]:
    """히트맵에 그릴 종목의 업종 이름. 한 번 받은 종목은 다시 묻지 않는다. 같이 오는 지금 시세는 버린다."""
    path, failed, wrong = folder / "industries.json", [], 0
    known = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    for code in [c for c in codes if c not in known]:
        try:
            body = kis.get("stock_price", "FHKST01010100", FID_COND_MRKT_DIV_CODE="J", FID_INPUT_ISCD=code)
            if name := str(body["output"].get("bstp_kor_isnm", "")).strip():  # 비어 온 종목은 다음에 다시 묻는다
                known[code] = name
            wrong = 0
        except CollectError as exc:
            failed.append(f"{code} {exc}")
            wrong += 1
        if wrong == GIVE_UP:
            break
    text = json.dumps(dict(sorted(known.items())), ensure_ascii=False, indent=0)
    _save(path, lambda tmp: tmp.write_text(text, encoding="utf-8"))
    return failed


def stress(folder: Path = FOLDER, client: httpx.Client | None = None) -> int:
    """미국 금융조사국의 금융 스트레스 지수. 파일 하나에 2000년부터의 값이 들어 있다."""
    try:
        reply = (client or httpx.Client(timeout=90)).get(load_config("sources.yaml")["ofr"]["stress"])
        rows = reply.raise_for_status().json()["OFRFSI"]["data"]
        found = {f"{dt.datetime.fromtimestamp(at / 1000, dt.UTC):%Y%m%d}": float(x) for at, x in rows if x is not None}
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        raise CollectError(f"미국 금융 스트레스 지수: {type(exc).__name__}") from exc
    first = load_config("market_now.yaml")["us"]["first"].replace("-", "")
    table = _line("stress", {d: x for d, x in found.items() if d >= first}).sort("date")
    if table.is_empty():
        raise CollectError("미국 금융 스트레스 지수: 값이 없습니다")
    _save(folder / "abroad.parquet", table.write_parquet)
    return table.height


def _line(name: str, found: dict[str, float]) -> pl.DataFrame:
    return pl.DataFrame({"date": [dt.datetime.strptime(d, "%Y%m%d").date() for d in found], "name": [name] * len(found),
                         "value": list(found.values())})


def _public(client: httpx.Client, cfg: dict, path: str, title: str, first: dt.date, last: dt.date):
    try:
        reply = client.get(f"{cfg['base_url']}/{path}", params={
            "serviceKey": secret("DATA_GO_KR_API_KEY"), "resultType": "json", "idxNm": title, "pageNo": 1,
            "numOfRows": cfg["page_size"], "beginBasDt": f"{first:%Y%m%d}", "endBasDt": f"{last + dt.timedelta(1):%Y%m%d}"})
        return parse_body(reply.text)
    except httpx.HTTPError as exc:
        raise CollectError(f"{title}: {type(exc).__name__} {redact(str(exc))[:200]}") from exc


def _bank(client: httpx.Client, cfg: dict, stat: str, item: str, first: dt.date, last: dt.date) -> list[dict]:
    url = (f"{cfg['base_url']}/StatisticSearch/{secret('ECOS_API_KEY')}/json/kr/1/10000/{stat}/D/"
           f"{first:%Y%m%d}/{last:%Y%m%d}/{item}")
    try:
        found = client.get(url).json().get("StatisticSearch") or {}
    except (httpx.HTTPError, ValueError) as exc:
        raise CollectError(f"ECOS: {redact(str(exc))[:200]}") from exc
    rows = found.get("row") or []
    if not rows or int(found["list_total_count"]) > len(rows):
        raise CollectError("ECOS: 시장금리가 다 오지 않았습니다")
    return rows
