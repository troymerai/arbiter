"""어떤 시세에서도 지켜져야 하는 성질."""

from __future__ import annotations

import datetime as dt
import math

import numpy as np
import polars as pl
import pytest

from arbiter.contracts import GateOutcome, GateResult, RunResult
from arbiter.engine import metrics
from arbiter.engine.costs import Costs
from arbiter.engine.evaluate import decide, evaluate, judge, neighbors, simple_version
from arbiter.engine.panel import build_panel, universe_by_year
from arbiter.engine.simulate import simulate
from arbiter.market.store import Market
from arbiter.settings import load_config

from .specs import BREAKOUT, REVERSAL, RULES, spec


@pytest.mark.parametrize("name", RULES)
def test_money_made_by_each_stock_adds_up(panel, name):
    run = simulate(panel, RULES[name], Costs.load(), 300, 1400)
    assert math.isclose(1 + run.gain.sum(), run.equity[-1], rel_tol=1e-9)
    assert (run.gain != 0).sum() >= len({t.code for t in run.trades})


@pytest.fixture(scope="module")
def panel(random_market):
    return build_panel(random_market, spec(BREAKOUT).universe, random_market.prices["date"].max())


@pytest.mark.parametrize("name", RULES)
def test_higher_cost_never_helps(panel, name):
    ends = [simulate(panel, RULES[name], Costs.load(m), 300, 1400).equity[-1] for m in (0, 1, 2, 4)]
    assert ends == sorted(ends, reverse=True) and ends[0] > ends[-1]


@pytest.mark.parametrize("name", RULES)
def test_future_prices_do_not_change_the_past(random_market, name):
    """어느 날 뒤의 시세를 모두 바꿔도 그날까지의 자산 곡선과 매매가 그대로다."""
    cut = 900
    full = build_panel(random_market, spec(BREAKOUT).universe, random_market.prices["date"].max())
    day = full.dates[cut]
    noise = pl.when(pl.col("date") > day).then(1.7 + (pl.col("close") % 7) / 10).otherwise(1.0)
    changed = random_market.prices.with_columns(
        *[(pl.col(c) * noise).alias(c) for c in ("open", "high", "low", "close", "volume", "value", "mcap")])
    # 그날 뒤로 종목 절반을 없애(상장폐지) 버린다
    changed = changed.filter((pl.col("date") <= day) | (pl.col("code") > "000200"))
    other = build_panel(Market(changed, random_market.riskfree, "changed"), spec(BREAKOUT).universe,
                        changed["date"].max())
    a = simulate(full, RULES[name], Costs.load(), 300, cut)
    b = simulate(other, RULES[name], Costs.load(), 300, cut)
    np.testing.assert_allclose(a.equity, b.equity, rtol=1e-12)
    assert [(t.code, t.bought, t.sold) for t in a.trades] == [(t.code, t.bought, t.sold) for t in b.trades]


def test_split_adjustment_is_invisible_to_returns(random_market):
    df = random_market.prices.filter(pl.col("code") == "000040").sort("date")
    jump = df.with_columns(r=(pl.col("close") * pl.col("factor")).pct_change())["r"].abs().max()
    assert df["factor"].max() == pytest.approx(5)
    assert jump < 0.15


def test_universe_uses_only_the_day_before(random_market):
    prices = random_market.prices
    picked = universe_by_year(prices, spec(BREAKOUT, count=5).universe)
    first_2022 = prices.filter(pl.col("date").dt.year() == 2022)["date"].min()
    boosted = prices.with_columns(mcap=pl.when(pl.col("date") >= first_2022).then(
        1e15 - pl.col("mcap")).otherwise(pl.col("mcap")))
    assert universe_by_year(boosted, spec(BREAKOUT, count=5).universe)[2022] == picked[2022]


def test_delisted_stock_stays_in_the_universe_until_it_is_gone(random_market, panel):
    k = panel.codes.index("000030")
    assert panel.member[850, k] and not panel.member[950, k]


def test_neighbors_change_one_number_each():
    names = [n for n, _ in neighbors(BREAKOUT, 0.2)]
    assert names == ["entry[0].right.highest_close.n 60 -> 48", "entry[0].right.highest_close.n 60 -> 72",
                     "hold_days 20 -> 16", "hold_days 20 -> 24", "max_positions 10 -> 8", "max_positions 10 -> 12"]
    assert simple_version(REVERSAL).filters == []


def test_evaluate_reports_every_gate(random_market):
    out = evaluate(spec(BREAKOUT), random_market, "synthetic", dt.date(2022, 1, 1), dt.date(2025, 9, 30))
    assert [g.gate for g in out.gates] == ["min_sample", "after_cost", "deflated_sharpe", "param_neighbors",
                                           "simple_version", "best_year_out"]
    assert out.runs["cost_x2"].strategy.cagr < out.runs["base"].strategy.cagr
    assert "synthetic.base.strategy.sharpe" in out.numbers()
    again = evaluate(spec(BREAKOUT), random_market, "synthetic", dt.date(2022, 1, 1), dt.date(2025, 9, 30))
    assert again == out  # 같은 입력이면 같은 결과


# ---------------------------------------------------------------- 지표와 관문


def test_metrics_by_hand():
    equity = np.array([1.0, 1.1, 0.99, 1.089])
    m = metrics.compute(equity, np.zeros(3), dt.date(2021, 1, 1), dt.date(2022, 1, 1))
    assert m.max_drawdown == pytest.approx(-0.1)
    r = np.array([0.1, -0.1, 0.1])
    assert m.sharpe == pytest.approx(r.mean() / r.std(ddof=1) * math.sqrt(252))
    assert m.sortino == pytest.approx(r.mean() / math.sqrt(0.01 / 3) * math.sqrt(252))
    assert m.cagr == pytest.approx(1.089 ** (365.25 / 365) - 1)


def test_deflated_sharpe_matches_the_plan():
    """개발 계획에 적은 값: 4년 자료에서 실력 없는 전략 100개의 1등은 연 샤프 1.3쯤, 10개는 0.8, 1000개는 1.6."""
    days = 4 * 252
    for trials, expected in ((10, 0.8), (100, 1.3), (1000, 1.6)):
        assert metrics.expected_max_sharpe(trials, days) * math.sqrt(252) == pytest.approx(expected, abs=0.05)
    rng = np.random.default_rng(0)
    x = rng.normal(0, 0.01, days)
    x += 0.0008 - x.mean()
    probs = [metrics.deflated_sharpe(x, n) for n in (1, 10, 100)]
    assert probs == sorted(probs, reverse=True) and probs[0] > 0.95 > probs[2]


def _run(label, excess, trades=200, years=4, yearly=None) -> RunResult:
    m = dict(volatility=0.2, max_drawdown=-0.2, sharpe=1.0, sortino=1.0, total_return=0.5)
    return RunResult(label=label, strategy={"cagr": 0.1 + excess, **m}, benchmark={"cagr": 0.1, **m},
                     excess_cagr=excess, trades=trades, years_with_trades=years, turnover_per_year=1,
                     average_positions=10, cost_paid=0.1, skipped_halted=0, skipped_limit=0, delisted_exits=0,
                     delisted_exits_while_halted=0,
                     yearly=yearly or {"2022": (0.2, 0.1), "2023": (0.2, 0.1), "2024": (0.2, 0.1), "2025": (0.2, 0.1)})


def _gates(extra_mean=0.002, **changes) -> dict[str, GateResult]:
    runs = {"base": _run("base", 0.05), "cost_x2": _run("cost_x2", 0.02), "simple": _run("simple", 0.04),
            "neighbor_00": _run("neighbor_00", 0.01), "neighbor_01": _run("neighbor_01", 0.02)} | changes
    x = np.random.default_rng(1).normal(0, 0.01, 1000)
    return {g.gate: g for g in judge(runs, x - x.mean() + extra_mean, 1, load_config("gates.v1.yaml"))}


def test_gate_outcomes_follow_the_table():
    assert decide(list(_gates().values())) == "pass"
    g = _gates(base=_run("base", 0.05, trades=99))
    assert g["min_sample"].outcome == "hold" and decide(list(g.values())) == "hold"
    g = _gates(cost_x2=_run("cost_x2", -0.01))
    assert g["after_cost"].outcome == "reject" and decide(list(g.values())) == "reject"
    g = _gates(extra_mean=0.0)  # 샤프가 0이지만 초과 성과는 플러스
    assert g["deflated_sharpe"].outcome == "hold" and decide(list(g.values())) == "hold"
    g = _gates(neighbor_00=_run("neighbor_00", -0.01))
    assert g["param_neighbors"].outcome == "reject"
    g = _gates(simple=_run("simple", -0.01))
    assert g["simple_version"].outcome == "hold"
    one_good_year = {"2022": (0.9, 0.1), "2023": (0.05, 0.1), "2024": (0.05, 0.1), "2025": (0.05, 0.1)}
    g = _gates(base=_run("base", 0.05, yearly=one_good_year))
    assert g["best_year_out"].outcome == "hold"


def test_small_sample_wins_over_rejection():
    gates = [GateResult(gate="min_sample", outcome=GateOutcome.hold),
             GateResult(gate="after_cost", outcome=GateOutcome.rejected)]
    assert decide(gates) == "hold"
