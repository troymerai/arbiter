"""받아 둔 투자자 매매동향에서 외국인과 기관의 순매수 금액을, 산업분류에서 업종을 만든다.

그날의 매매동향은 장이 끝난 뒤에 나온다. 이 표를 쓰는 신호는 모두 다음 거래일 시가에 체결하므로 앞서 본 것이 없다.
업종은 지금의 표준산업분류 하나뿐이라 과거에도 그대로 쓴다. 사업이 바뀐 회사는 예전 업종과 다를 수 있다.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import polars as pl

from arbiter.collect.kis import FOLDER
from arbiter.settings import CLEAN, load_config

MILLION = 1_000_000
WON = {"foreign": "frgn_ntby_tr_pbmn", "institution": "orgn_ntby_tr_pbmn"}  # 백만 원
SHARES = ("frgn_ntby_qty", "orgn_ntby_qty", "prsn_ntby_qty", "etc_ntby_qty")  # 외국인, 기관, 개인, 기타. 더하면 0이다


def build(folder: Path = FOLDER) -> pl.DataFrame:
    """날마다, 종목마다 한 줄. 검사에 쓸 거래대금과 수량의 합도 함께 둔다."""
    number = lambda name: pl.col(name).cast(pl.Int64)  # noqa: E731
    tables = [
        pl.read_parquet(path).select(
            pl.col("stck_bsop_date").str.to_date("%Y%m%d").alias("date"), pl.lit(path.stem).alias("code"),
            *[(number(col) * MILLION).cast(pl.Float64).alias(who) for who, col in WON.items()],
            number("acml_tr_pbmn").alias("value"), pl.sum_horizontal(number(c) for c in SHARES).alias("left_over"),
            pl.max_horizontal(number(c).abs() for c in SHARES).alias("largest"))
        for path in sorted((folder / "flows").glob("*.parquet"))]
    return pl.concat(tables).sort("code", "date")


def sector_of(industry_code: str) -> str:
    """여섯 자리 산업분류에서 업종을 고른다. "032604"의 26은 전자 제조업, 뒤의 04는 그 안의 네 번째 갈래다."""
    if len(industry_code) != 6 or not industry_code.isdigit():
        return ""
    group = industry_code[2:4] + str(int(industry_code[4:]))
    for name, codes in load_config("stock_sectors.yaml")["sectors"].items():
        if group in codes or industry_code[2:4] in codes:
            return name
    return ""


def sectors(folder: Path = FOLDER) -> pl.DataFrame:
    info = json.loads((folder / "stocks.json").read_text(encoding="utf-8"))
    return pl.DataFrame([{"code": c, "sector": sector_of(x["industry_code"])} for c, x in sorted(info.items())],
                        schema={"code": pl.String, "sector": pl.String})


def check(table: pl.DataFrame, named: pl.DataFrame, prices: pl.DataFrame) -> dict:
    """wrong에 하나라도 있으면 쓰지 않는다. 나머지는 알아 두면 되는 숫자다."""
    last = dt.date.fromisoformat(load_config("sources.yaml")["kis"]["last_date"])
    traded = prices.filter(pl.col("code").is_in(table["code"].unique().implode()) & ~pl.col("halted")
                           & (pl.col("date") <= last)).select("date", "code", pl.col("value").alias("ours"))
    both = traded.join(table, on=["date", "code"], how="left")
    seen = both.filter(pl.col("value").is_not_null())
    same = float((((seen["value"] - seen["ours"]).abs() <= seen["ours"] * 0.001).mean()) or 0)
    missing = both.filter(pl.col("value").is_null())
    odd = table.filter(pl.col("left_over").abs() > pl.max_horizontal(pl.col("largest") * 0.01, 10))
    per_sector = named.group_by("sector").len().sort("len", descending=True)
    found = {
        "봉인 구간의 날짜": table.filter(pl.col("date") > last).height,
        "시세에 없는 날짜": table.join(prices.select("date").unique(), on="date", how="anti").height,
        "같은 날이 두 번": table.height - table.unique(["date", "code"]).height,
        "거래대금이 시세와 다른 비율이 1%를 넘음": int(same < 0.99),
        "거래한 날의 자료가 0.5% 넘게 빠짐": int(missing.height > 0.005 * traded.height),
        "사고판 수량의 합이 0이 아닌 날이 0.5%를 넘음": int(odd.height > 0.005 * table.height),
    }
    return {
        "stocks": table["code"].n_unique(), "rows": table.height, "first": table["date"].min(), "last": table["date"].max(),
        "same_value": round(same, 5), "missing_days": missing.height,
        "missing_most": missing.group_by("code").len().sort("len", descending=True).head(5).rows(),
        "not_zero_sum": odd.height, "sectors": dict(per_sector.iter_rows()),
        "wrong": [name for name, count in found.items() if count],
    }


def write(table: pl.DataFrame, named: pl.DataFrame, clean: Path = CLEAN) -> Path:
    path = clean / "investors.parquet"
    named.write_parquet(clean / "sectors.parquet")
    table.select("date", "code", *WON).write_parquet(path)
    return path
