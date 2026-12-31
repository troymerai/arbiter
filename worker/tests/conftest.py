"""가짜 시세를 만드는 도구. 실제 시세 없이 어디서나 돈다."""

from __future__ import annotations

import datetime as dt

import numpy as np
import polars as pl
import pytest

from arbiter.market.clean import add_adjustment, finish
from arbiter.market.store import Market


def business_days(start: dt.date, n: int) -> list[dt.date]:
    out, day = [], start
    while len(out) < n:
        if day.weekday() < 5:
            out.append(day)
        day += dt.timedelta(1)
    return out


def make_market(table: dict[str, list[tuple]], start: dt.date = dt.date(2021, 1, 4), market: str = "KOSPI",
                rate: float = 0.0, days: list[dt.date] | None = None) -> Market:
    """table: 종목 -> 날마다 (시가, 종가) 또는 (시가, 종가, 기준가). None은 상장 전이나 폐지 뒤, 'halt'는 거래정지."""
    length = max(len(v) for v in table.values())
    days = days or business_days(start, length)
    rows = []
    for rank, (code, series) in enumerate(table.items()):
        prev = None
        for day, cell in zip(days, series, strict=False):
            if cell is None:
                continue
            if cell == "halt":
                o, c, base, vol = 0.0, prev, prev, 0.0
            else:
                o, c = float(cell[0]), float(cell[1])
                base = float(cell[2]) if len(cell) > 2 else (prev if prev is not None else o)
                vol = 1000.0
            rows.append({"date": day, "code": code, "name": f"회사{code}", "market": market, "close": c, "vs": c - base,
                         "open": o, "high": max(o, c), "low": min(o, c), "volume": vol, "value": vol * c,
                         "mcap": 1e12 / (rank + 1), "shares": 1e6})
            prev = c
    prices = finish(add_adjustment(pl.DataFrame(rows)))
    return Market(prices, pl.DataFrame({"date": [days[0] - dt.timedelta(5)], "rate": [rate]}), "synthetic")


@pytest.fixture(scope="session")
def random_market() -> Market:
    """종목 40개, 6년. 분할, 거래정지, 상장폐지가 섞여 있다."""
    rng = np.random.default_rng(7)
    days = business_days(dt.date(2020, 1, 2), 1500)
    table: dict[str, list] = {}
    for k in range(40):
        price, series = 10_000.0 * (1 + k % 5), []
        drift = rng.normal(0.0002, 0.0004)
        for t in range(len(days)):
            if k == 3 and t > 900:  # 상장폐지
                series.append(None)
                continue
            if k % 7 == 2 and 600 < t < 615:
                series.append("halt")
                continue
            base = price
            if k % 9 == 4 and t == 700:  # 5대 1 액면분할
                base = price / 5
            o = max(base * (1 + rng.normal(0, 0.006)), 1)
            c = max(o * (1 + drift + rng.normal(0, 0.02)), 1)
            series.append((o, c, base))
            price = c
        table[f"{k:05d}0"] = series
    return make_market(table, days=days, rate=0.03)
