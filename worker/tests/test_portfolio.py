"""모의 포트폴리오. 값은 모두 손으로 계산해 맞춘다."""

from __future__ import annotations

import datetime as dt

import numpy as np
import pytest

from arbiter.engine.costs import Costs
from arbiter.engine.portfolio import BASE, Sleeve, average, risk_shares, run_portfolio, sharpe_error, targets
from arbiter.settings import load_config

CFG = load_config("portfolio.yaml")
FREE = Costs({"version": 0, "commission_per_side": 0.0, "slippage_per_side": {"stock": 0.0, "etf": 0.0}, "etf_sell_tax": 0.0,
              "sell_tax": [{"from": "2000-01-01", "KOSPI": 0.0, "KOSDAQ": 0.0}]})


def weekdays(n: int, start: dt.date = dt.date(2025, 1, 6)) -> list[dt.date]:  # 월요일부터
    return [start + dt.timedelta(days=7 * (i // 5) + i % 5) for i in range(n)]


def since(day: dt.date) -> tuple:
    return ((day, None),)


def line(*returns: float) -> np.ndarray:
    return np.cumprod([1.0, *(1 + r for r in returns)])


def test_no_passed_strategy_means_all_in_the_index():
    base = line(0.01, -0.02, 0.03, 0.0, 0.01, 0.02)
    book = run_portfolio(weekdays(7), base, [], Costs.load(), CFG)
    assert np.allclose(book.values, base) and book.weights[-1] == {BASE: 1.0} and not book.changes and book.cost == 0


@pytest.mark.parametrize("n, share, left", [(0, 0, 1), (1, 0.25, 0.75), (3, 0.25, 0.25), (4, 0.25, 0), (5, 0.2, 0)])
def test_equal_shares_up_to_a_quarter(n, share, left):
    got = targets([f"s{i}" for i in range(n)], 0.25)
    assert got[BASE] == pytest.approx(left) and all(got[f"s{i}"] == pytest.approx(share) for i in range(n))


def test_joins_after_the_first_week_end_and_matches_a_hand_calculation():
    """수요일에 통과한 전략은 금요일에 정하고 다음 월요일 종가에 담는다. 담기 전 수익은 세지 않는다."""
    days = weekdays(8)
    base = line(0, 0, 0, 0, 0.10, 0.0, 0.10)
    mine = line(0.5, 0.5, 0.5, 0.5, 0.5, 0.20, 0.0)
    book = run_portfolio(days, base, [Sleeve("a", mine, -0.3, since(days[2]))], FREE, CFG)
    assert book.changes == [(days[4], "a", "add")]
    assert np.allclose(book.values[:5], 1.0) and book.values[5] == pytest.approx(1.1)  # 월요일 종가까지는 지수
    assert book.values[6] == pytest.approx(1.1 * (0.25 * 1.2 + 0.75 * 1.0))
    assert book.values[7] == pytest.approx(1.1 * (0.25 * 1.2 * 1.0 + 0.75 * 1.0 * 1.1))


def test_moving_money_costs_what_the_config_says():
    days, flat = weekdays(7), np.ones(7)
    cfg = Costs.load().cfg
    book = run_portfolio(days, flat, [Sleeve("a", flat, -0.3, since(days[0]))], Costs.load(), CFG)
    buy = cfg["commission_per_side"] + cfg["slippage_per_side"]["stock"]
    sell = cfg["commission_per_side"] + cfg["slippage_per_side"]["etf"]
    assert 1 - book.values[-1] == pytest.approx(0.25 * (buy + sell)) == pytest.approx(book.cost)


def test_leaves_when_it_loses_one_and_a_half_times_the_backtest_drawdown():
    days = weekdays(16)
    fall = line(*[0.0] * 6, -0.10, -0.10, 0.0, 0.0, *[0.0] * 5)  # 담은 뒤 19%를 잃는다. 백테스트에서는 12%
    book = run_portfolio(days, np.ones(16), [Sleeve("a", fall, -0.12, since(days[0]))], FREE, CFG)
    assert [c[1:] for c in book.changes] == [("a", "add"), ("a", "drawdown")] and book.weights[-1] == {BASE: 1.0}
    calm = run_portfolio(days, np.ones(16), [Sleeve("a", fall, -0.13, since(days[0]))], FREE, CFG)
    assert [c[2] for c in calm.changes] == ["add"]


def test_a_strategy_that_fails_the_review_leaves_until_it_passes_again():
    days = weekdays(30)
    spans = ((days[0], days[8]), (days[17], None))
    book = run_portfolio(days, np.ones(30), [Sleeve("a", np.ones(30), -0.1, spans)], FREE, CFG)
    assert [(c[0], c[2]) for c in book.changes] == [(days[4], "add"), (days[9], "review"), (days[19], "add")]


def test_later_data_never_changes_earlier_values():
    rng = np.random.default_rng(3)
    days, base = weekdays(60), line(*rng.normal(0, 0.01, 59))
    lines = [line(*rng.normal(0, 0.03, 59)) for _ in range(3)]

    def run(n: int):
        return run_portfolio(days[:n], base[:n], [Sleeve(f"s{i}", x[:n], -0.05, since(days[i * 7])) for i, x in enumerate(lines)],
                             Costs.load(), CFG)

    whole = run(60)
    for n in (11, 25, 44):
        assert np.array_equal(run(n).values, whole.values[:n]) and np.array_equal(run(n).values, run(n).values)


def test_parts_add_up_to_the_whole():
    rng = np.random.default_rng(5)
    days, base = weekdays(80), line(*rng.normal(0, 0.01, 79))
    book = run_portfolio(days, base, [Sleeve("a", line(*rng.normal(0, 0.02, 79)), -0.9, since(days[0]))], FREE, CFG)
    shares = risk_shares(book)
    assert sum(r for _, r in shares.values()) == pytest.approx(1.0)
    daily = book.values[1:] / book.values[:-1] - 1
    assert sum(g for g, _ in shares.values()) == pytest.approx(daily.sum())


def test_average_and_error_width():
    assert np.allclose(average([np.array([1.0, 2.0]), np.array([2.0, 2.0])]), [1.0, 1.5]) and average([]) is None
    assert sharpe_error(0.5, 252) == pytest.approx(1.96, abs=0.01)  # 1년이면 위아래로 2 가까이 벗어난다
