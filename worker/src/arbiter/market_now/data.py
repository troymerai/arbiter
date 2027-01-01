"""시장 상태 탭이 읽는 자료. 2026년 시세는 받은 원본에서 바로 읽는다.

봉인된 표(sealed/)는 열지 않는다. 그 표는 판결 단계에서 store.open_sealed로만 연다.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import polars as pl

from arbiter.collect.public_data import read_raw
from arbiter.market.clean import add_adjustment, day_frame, finish, raw_days, segment
from arbiter.market.store import load_index
from arbiter.market_now.collect import FOLDER, empty_flows
from arbiter.settings import CLEAN

STOCK_DAYS = 760   # 1년 신고가와 200일 평균을 구하고도 1년 치 점수를 매길 만큼
INDEX_DAYS = 270
ETF_DAYS = 30
COLUMNS = ["date", "code", "name", "market", "close", "base", "value", "mcap", "halted"]


@dataclass(frozen=True)
class Now:
    """as_of까지의 자료. 그 뒤의 날은 들어 있지 않다."""

    as_of: dt.date
    kospi: pl.DataFrame          # date, close (2020년부터)
    indexes: pl.DataFrame        # date, group, name, close, mcap
    stocks: pl.DataFrame         # COLUMNS
    etfs: pl.DataFrame           # COLUMNS
    gauges: pl.DataFrame         # date, name, value
    index_flows: pl.DataFrame    # date, code, foreign, institution, person (원)
    etf_flows: pl.DataFrame
    abroad: pl.DataFrame         # date, name, value
    industries: dict[str, str] = field(default_factory=dict)   # 종목코드와 업종 이름


COMMON = pl.col("code").str.ends_with("0") & ~pl.col("name").str.contains("스팩")   # 우선주와 스팩은 뺀다


def heat_stocks(stocks: pl.DataFrame, count: int) -> pl.DataFrame:
    """시장마다 시가총액이 큰 보통주."""
    today = stocks.filter((pl.col("date") == stocks["date"].max()) & pl.col("market").is_in(["KOSPI", "KOSDAQ"]) & COMMON)
    return today.sort(["mcap", "code"], descending=[True, False]).group_by("market", maintain_order=True).head(count)


def _prices(dataset: str, days: list[dt.date]) -> pl.DataFrame:
    return finish(add_adjustment(pl.concat([day_frame(read_raw(dataset, d), dataset) for d in days]))).select(COLUMNS)


def _indexes(days: list[dt.date]) -> pl.DataFrame:
    rows = [(d, r["idxCsf"], r["idxNm"], float(r["clpr"]), float(r["lstgMrktTotAmt"] or 0))
            for d in days for r in read_raw("index", d)]
    return pl.DataFrame(rows, schema=["date", "group", "name", "close", "mcap"], orient="row").unique(
        ["date", "group", "name"], keep="first", maintain_order=True)


def last_day() -> dt.date:
    """주식, ETF, 지수가 모두 올라온 마지막 날."""
    return min(raw_days(name)[-1] for name in ("stock", "etf", "index"))


def group_etfs(etfs: pl.DataFrame, cfg: dict) -> list[tuple[str, str, str]]:
    """묶음마다 시가총액이 가장 큰 ETF 하나: 종목코드, 묶음, 이름."""
    today = etfs.filter((pl.col("date") == etfs["date"].max()) & ~pl.col("name").str.contains(cfg["not"])).sort(
        ["mcap", "code"], descending=[True, False])
    named, out = today.select("code", "name").rows(), []
    for group, words in cfg["groups"].items():
        out += [(code, group, name) for code, name in named if re.search(words, name)][:1]
    return out


def flow_etfs(etfs: pl.DataFrame, cfg: dict) -> list[str]:
    """수급을 받을 ETF: 거래대금 상위와 묶음의 대표."""
    busy = etfs.filter(pl.col("date") == etfs["date"].max()).sort(["value", "code"], descending=[True, False])
    return list(dict.fromkeys([*busy["code"].head(cfg["flow_count"]), *(code for code, *_ in group_etfs(etfs, cfg))]))


def load(as_of: dt.date | None = None, folder: Path = FOLDER) -> Now:
    as_of = as_of or last_day()
    stock, etf, index = ([d for d in raw_days(name) if d <= as_of] for name in ("stock", "etf", "index"))
    new = segment("sealed")[0]
    fresh = [d for d in stock if d >= new]
    first = stock[-min(STOCK_DAYS, len(stock))]
    old = pl.scan_parquet(CLEAN / "stock.parquet").filter(
        (pl.col("date") >= first) & (pl.col("date") <= as_of)).select(COLUMNS).collect()
    kospi = [load_index("KOSPI").filter(pl.col("date") <= as_of)]
    if index[-1] >= new:
        kospi.append(_indexes([d for d in index if d >= new]).filter(
            (pl.col("group") == "KOSPI시리즈") & (pl.col("name") == "코스피")).select("date", "close"))

    def kept(name: str, empty: pl.DataFrame | None = None) -> pl.DataFrame:
        path = folder / f"{name}.parquet"
        return (pl.read_parquet(path) if path.exists() else empty_flows() if empty is None else empty).filter(
            pl.col("date") <= as_of)

    names = folder / "industries.json"

    return Now(as_of, pl.concat(kospi).sort("date"), _indexes(index[-INDEX_DAYS:]),
               pl.concat([old, *([_prices("stock", fresh)] if fresh else [])]), _prices("etf", etf[-ETF_DAYS:]),
               kept("gauges"), kept("index_flows"), kept("etf_flows"),
               kept("abroad", pl.DataFrame(schema={"date": pl.Date, "name": pl.String, "value": pl.Float64})),
               json.loads(names.read_text(encoding="utf-8")) if names.exists() else {})
