"""오실레이터. 값마다 손으로 풀어 쓴 계산과 맞추고, 뒷날 자료가 앞날 값을 바꾸지 않는지 본다."""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import replace

import numpy as np
import polars as pl
import pytest

from arbiter.contracts import Factor, StrategySpec, Universe
from arbiter.engine import oscillators as osc
from arbiter.engine.evaluate import evaluate
from arbiter.engine.panel import _one_per_sector, build_panel
from arbiter.market.store import Market
from arbiter.settings import REPO
from tests.conftest import make_market

NAN = float("nan")


def test_ema_starts_at_the_first_value():
    got = osc.ema(np.array([[NAN, 1.0], [10.0, 2.0], [20.0, 3.0], [NAN, 3.0]]), 3)  # 무게는 2 / (3 + 1) = 0.5
    assert np.array_equal(got, [[NAN, 1.0], [10.0, 1.5], [15.0, 2.25], [15.0, 2.625]], equal_nan=True)


def test_rank_counts_only_the_past():
    got = osc.rank_in_past(np.array([3.0, 1.0, 2.0, 5.0, NAN, 1.0]), 3)
    assert np.allclose(got, [NAN, NAN, 200 / 3, 100.0, NAN, NAN], equal_nan=True)


def test_rsi_by_hand():
    got = osc.rsi(np.array([10.0, 12.0, 11.0, 11.0, 11.0, 11.0]), 2)  # 오른 2와 내린 1: 2 / 3
    assert got[2] == pytest.approx(200 / 3) and got[3] == 0.0 and got[4] == got[5] == 50.0 and np.isnan(got[1])


def test_flow_by_hand():
    """한 종목을 정의 그대로 하루씩 계산한 값과 견준다."""
    rng = np.random.default_rng(4)
    n, days = 5, 90
    close = 100 * np.cumprod(1 + rng.normal(0, 0.05, days))
    place, turnover = rng.uniform(-1, 1, days), rng.uniform(0, 0.03, days)
    flow = [NAN]
    for t in range(1, days):
        move = min(max(close[t] / close[t - 1] - 1, -0.10), 0.10) / 0.10
        flow.append((0.6 * place[t] + 0.4 * move) * turnover[t] * 100)
    fast = slow = signal = None
    want = []
    for t in range(days):
        if t < n:
            want.append(NAN)
            continue
        total = sum(flow[t - n + 1: t + 1])
        fast = total if fast is None else fast + 2 / 13 * (total - fast)
        slow = total if slow is None else slow + 2 / 27 * (total - slow)
        signal = fast - slow if signal is None else signal + 2 / 11 * (fast - slow - signal)
        want.append(fast - slow - signal if t >= n + 36 else NAN)
    got = osc.flow_osc(close[:, None], place[:, None], turnover[:, None], n)[:, 0]
    assert np.allclose(got, want, equal_nan=True) and np.isfinite(got).sum() == days - n - 36


def test_where_the_close_sits_in_the_day():
    market = make_market({"A00000": [(100, 100)] * 3})
    day = [(100.0, 110.0, 90.0, 105.0), (100.0, 100.0, 100.0, 100.0), (100.0, 120.0, 100.0, 120.0)]
    frame = market.prices.with_columns(**{k: pl.Series([d[i] for d in day]) for i, k in enumerate(("open", "high", "low", "close"))})
    panel = build_panel(replace(market, prices=frame), Universe(count=1), dt.date(2021, 12, 31))
    assert panel.place[:, 0].tolist() == [0.5, 0.0, 1.0]  # ((105-90)-(110-105))/20, 폭이 없으면 0, 고가에서 끝나면 1
    assert np.allclose(panel.turnover[:, 0], 1000 / 1e6)


def test_breadth_by_hand():
    """거래량에 등락폭을 곱한 것 가운데 오른 종목의 몫: 300 x 2% 대 100 x 6%면 절반이다."""
    close = np.array([[100.0, 100.0, 100.0], [102.0, 94.0, 200.0], [102.0, 94.0, 200.0]])
    volume = np.array([[300.0, 100.0, 9e9]] * 3)
    member = np.array([[True, True, False]] * 3)  # 종목군이 아닌 종목은 세지 않는다
    size_up, size_down = 300 * 0.02, 100 * 0.06
    assert size_up / (size_up + size_down) == pytest.approx(0.5)
    seen = {}
    real = osc.moving_mean
    osc.moving_mean = lambda a, n: seen.setdefault("share", a.copy())
    try:
        osc.breadth(close, volume, member, 1)
    finally:
        osc.moving_mean = real
    assert np.isnan(seen["share"][0]) and seen["share"][1] == pytest.approx(0.5) and seen["share"][2] == 0.5


def test_lowest_before_leaves_today_out():
    assert np.array_equal(osc.lowest_before(np.array([5.0, 1.0, 3.0, 0.0, 9.0]), 2), [NAN, NAN, 1.0, 1.0, 0.0], equal_nan=True)


@pytest.fixture(scope="module")
def market(random_market) -> Market:
    days = random_market.prices["date"].unique().sort()
    line = 1000 * np.cumprod(1 + np.random.default_rng(2).normal(0.0002, 0.012, len(days)))
    return replace(random_market, index=pl.DataFrame({"date": days, "close": line}))


FACTORS = [Factor(kind="flow_osc", n=5), Factor(kind="fear_greed", n=252), Factor(kind="breadth", n=5),
           Factor(kind="breadth_low", n=5)]


@pytest.mark.parametrize("f", FACTORS, ids=lambda f: f.kind)
def test_later_prices_do_not_change_earlier_values(market, f):
    cut = dt.date(2023, 6, 30)
    later = pl.col("date") > cut
    other = replace(market, prices=market.prices.with_columns(
        close=pl.when(later).then(pl.col("close") * 3).otherwise(pl.col("close")),
        volume=pl.when(later).then(pl.col("volume") * 7).otherwise(pl.col("volume"))),
        index=market.index.with_columns(close=pl.when(later).then(1.0).otherwise(pl.col("close"))))
    end = dt.date(2024, 12, 31)
    a, b = (build_panel(m, Universe(count=30), end) for m in (market, other))
    n = sum(d <= cut for d in a.dates)
    x, y = a.factor(f)[:n], b.factor(f)[:n]
    assert np.isfinite(x).any() and np.array_equal(x, y, equal_nan=True)
    assert not np.array_equal(a.factor(f)[n:], b.factor(f)[n:], equal_nan=True)


@pytest.mark.parametrize("name", ["flow", "fear-reversal", "breadth"])
def test_new_strategies_run_through_every_gate(market, name):
    raw = json.loads((REPO / f"contracts/examples/strategy-spec.{name}.json").read_text(encoding="utf-8"))
    spec = StrategySpec.model_validate(raw | {"universe": {"count": 30}})
    result = evaluate(spec, market, "synthetic", dt.date(2022, 1, 1), dt.date(2025, 6, 30))
    assert result.runs["base"].trades > 0 and len(result.gates) == 6


def test_market_wide_value_is_the_same_for_every_stock(market):
    panel = build_panel(market, Universe(count=30), dt.date(2024, 12, 31))
    line = panel.factor(FACTORS[1])[-1]
    assert np.ptp(line) == 0 and 0 <= line[0] <= 100
    bare = build_panel(replace(market, index=None), Universe(count=30), dt.date(2024, 12, 31))
    assert np.isnan(bare.factor(FACTORS[1])).all()  # 지수가 없으면 조건이 한 번도 맞지 않는다


def test_one_fund_per_sector():
    names = ["KODEX 반도체", "TIGER 반도체", "TIGER 미국필라델피아반도체나스닥", "KODEX 은행", "KODEX 200", "KODEX 반도체레버리지"]
    funds = pl.DataFrame({"name": names, "code": list("abcdef"), "mcap": [5.0, 9.0, 99.0, 1.0, 500.0, 50.0], "market": ["ETF"] * 6})
    assert _one_per_sector(funds)["name"].to_list() == ["TIGER 반도체", "KODEX 은행"]
