"""시장 상태 탭을 시험할 가짜 자료. 진짜 시세와 수급은 들어 있지 않다."""

from __future__ import annotations

import datetime as dt

import numpy as np
import polars as pl

from arbiter.market_now.data import Now
from arbiter.settings import load_config

from .conftest import business_days

ETFS = ["가짜 200", "가짜 코스닥150", "가짜 미국S&P500", "가짜 미국나스닥100", "가짜 반도체", "가짜 2차전지", "가짜 자동차", "가짜 은행",
        "가짜 조선", "가짜 방산", "가짜 바이오", "가짜 전력", "가짜 국고채10년", "가짜 금현물", "가짜 레버리지"]


def fake_now(cut: int = 0) -> Now:
    """cut을 주면 마지막 며칠이 아직 오지 않은 때의 자료가 된다."""
    rng, cfg = np.random.default_rng(3), load_config("market_now.yaml")
    days = business_days(dt.date(2020, 1, 2), 1300)
    last = days[len(days) - 1 - cut]

    def walk(n: int, start: float, spread: float = 0.012) -> np.ndarray:
        return start * np.exp(np.cumsum(rng.normal(0.0002, spread, n)))

    def prices(n: int, names: list[str], market: str, codes: list[str]) -> pl.DataFrame:
        parts = []
        for k, (code, name) in enumerate(zip(codes, names, strict=True)):
            close = walk(n, 10_000)
            parts.append(pl.DataFrame({
                "date": days[-n:], "code": code, "name": name, "market": market, "close": close,
                "base": np.concatenate([close[:1], close[:-1]]), "value": close * 1e6 * (k + 1), "mcap": 2e11 * (k + 1),
                "halted": False}))
        return pl.concat(parts)

    def lines(table: dict[str, np.ndarray], key: str) -> pl.DataFrame:
        return pl.concat([pl.DataFrame({"date": days[-len(v):], key: k, "value": v}) for k, v in table.items()])

    flow_codes = [c for c, *_ in cfg["indexes"].values()] + [c for s in cfg["sectors"].values() for c in s]
    groups = {(g, name) for _, _, g, name in cfg["indexes"].values()}
    groups |= {(cfg["indexes"][m][2], name) for m, names in cfg["sectors"].items() for name in names.values()}
    flow = lambda codes, n: pl.concat([pl.DataFrame({  # noqa: E731
        "date": days[-n:], "code": c, "foreign": (a := rng.normal(0, 5e10, n)), "institution": (b := rng.normal(0, 5e10, n)),
        "person": -a - b}) for c in codes])
    etf_codes = [f"E{k:05d}" for k in range(len(ETFS))]
    stocks = [prices(760, [f"회사{m}{k}" for k in range(12)], m, [f"{at}{k:04d}0" for k in range(12)])
              for at, m in enumerate(("KOSPI", "KOSDAQ"))]
    made = Now(
        last, pl.DataFrame({"date": days, "close": walk(len(days), 2000)}),
        pl.concat([pl.DataFrame({"date": days[-270:], "group": g, "name": name, "close": walk(270, 1000), "mcap": 1e14})
                   for g, name in sorted(groups)]),
        pl.concat(stocks), prices(30, ETFS, "ETF", etf_codes),
        lines({"volatility": 20 + walk(700, 5), "bond": walk(700, 100, 0.002), "safe_rate": walk(700, 3, 0.003),
               "risky_rate": 6 + walk(700, 3, 0.003)}, "name"),
        flow(flow_codes, 200), flow(etf_codes, 30), lines({"stress": walk(400, 1) - 2}, "name"))
    kept = {k: v.filter(pl.col("date") <= last) for k, v in vars(made).items() if isinstance(v, pl.DataFrame)}
    names = {code: ["전기·전자", "금융", "IT 서비스", "제약"][k % 4] for k, code in enumerate(made.stocks["code"].unique().sort()[:-1])}
    return Now(last, **kept, industries=names)


class FakeConn:
    """공개 전략 두 개의 마지막 판결만 돌려준다."""

    def __init__(self, now: Now):
        rng, days = np.random.default_rng(5), now.kospi["date"].to_list()[-600:]
        line = lambda: np.exp(np.cumsum(rng.normal(0.0003, 0.01, len(days)))).tolist()  # noqa: E731
        self.rows = [(k, name, verdict, [[str(d), a, b] for d, a, b in zip(days, line(), line(), strict=True)])
                     for k, name, verdict in ((1, "가짜 모멘텀", "hold"), (2, "수급 오실레이터", "reject"))]

    def execute(self, *_):
        return self

    def fetchall(self):
        return self.rows
