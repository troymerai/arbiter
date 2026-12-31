"""백테스트에 쓰기 전에 시세를 검사한다. 하나라도 틀리면 ok가 False다."""

from __future__ import annotations

import datetime as dt

import exchange_calendars
import polars as pl

from arbiter.collect.public_data import raw_path
from arbiter.market.clean import raw_days, segment
from arbiter.settings import CLEAN, SEALED, load_config

# 이미 알려진 사실과 대조하는 사례
SPLITS = [("035720", dt.date(2021, 4, 15), 5.0, "카카오 5대 1 액면분할")]
DELISTED = [("048260", dt.date(2023, 8, 11), "오스템임플란트 상장폐지 전 마지막 날")]


def missing_against_calendar(days: list[dt.date]) -> dict[str, list[str]]:
    """거래소 달력과 견준다. 달력에 없는 임시 휴장일이 있어 서로 다른 날을 양쪽 다 적는다."""
    cal = exchange_calendars.get_calendar("XKRX", start="2020-01-02", end=max(days).isoformat())
    expected = {d.date() for d in cal.sessions}
    have = set(days)
    return {"calendar_only": sorted(d.isoformat() for d in expected - have),
            "data_only": sorted(d.isoformat() for d in have - expected)}


def run_checks() -> dict:
    stock = pl.read_parquet(CLEAN / "stock.parquet")
    etf = pl.read_parquet(CLEAN / "etf.parquet")
    index = pl.read_parquet(CLEAN / "index.parquet")
    report: dict = {}
    bad: list[str] = []

    days = raw_days("stock")
    report["days"] = {"count": len(days), "first": days[0], "last": days[-1], **missing_against_calendar(days)}
    uneven = [f"{d} {s}" for d in days for s in ("etf", "index", "listed") if not raw_path(s, d).exists()]
    if uneven:
        bad.append(f"자료 네 가지 가운데 빠진 날: {uneven[:5]}")
    if clean_last := max(stock["date"].max(), etf["date"].max(), index["date"].max()):
        if clean_last >= segment("sealed")[0]:
            bad.append("clean에 봉인 구간의 날짜가 있음")
    for name, df in (("stock", stock), ("etf", etf)):
        dup = df.height - df.select("date", "code").unique().height
        negative = df.filter((pl.col("close") <= 0) | (pl.col("volume") < 0)).height
        order = df.filter(~pl.col("halted") & ((pl.col("high") < pl.max_horizontal("open", "close"))
                                               | (pl.col("low") > pl.min_horizontal("open", "close")))).height
        report[name] = {"rows": df.height, "codes": df["code"].n_unique(), "duplicates": dup,
                        "bad_price": negative, "high_low_wrong": order,
                        "halted_rows": int(df["halted"].sum())}
        if dup or negative or order:
            bad.append(f"{name}: 중복 {dup}, 이상한 값 {negative}, 고가·저가 어긋남 {order}")
        low = df.group_by("date").len().filter(
            pl.col("len") < load_config("sources.yaml")["data_go_kr"]["datasets"][name]["min_rows"])
        if low.height:
            bad.append(f"{name}: 종목 수가 너무 적은 날 {low.height}일")

    report["splits"] = {}
    for code, day, times, label in SPLITS:
        row = stock.filter((pl.col("code") == code) & (pl.col("date") == day))
        step = row["step"][0] if row.height else None
        report["splits"][label] = step
        if step is None or abs(step / times - 1) > 0.01:
            bad.append(f"{label}: 계수가 {step}")
    report["delisted"] = {}
    for code, day, label in DELISTED:
        last = stock.filter(pl.col("code") == code)["date"].max()
        report["delisted"][label] = last
        if last != day:
            bad.append(f"{label}: {last}")

    # 수정주가로 본 하루 수익률이 가격제한폭을 넘는 경우. 신규 상장일과 정리매매에서만 나와야 한다
    moves = stock.sort("code", "date").with_columns(
        r=(pl.col("close") * pl.col("factor")).pct_change().over("code"),
        age=pl.int_range(pl.len()).over("code"),
        left=(pl.len() - 1 - pl.int_range(pl.len())).over("code"),
    ).filter(pl.col("market").is_in(["KOSPI", "KOSDAQ"]) & (pl.col("r").abs() > 0.305))
    middle = moves.filter((pl.col("age") > 5) & (pl.col("left") > 12))
    report["over_limit"] = {"all": moves.height, "not_new_or_leaving": middle.height,
                            "sample": middle.select("date", "code", "name", "r").head(12).rows()}
    survivors = stock.filter(pl.col("date") == stock["date"].max())["code"].n_unique()
    report["gone_codes"] = stock["code"].n_unique() - survivors
    report["ok"], report["problems"] = not bad, bad
    return report


def sealed_exists() -> bool:
    """봉인 구간은 파일이 있는지만 본다. 내용은 읽지 않는다."""
    return (SEALED / "stock.parquet").exists()
