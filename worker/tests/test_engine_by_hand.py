"""손으로 계산한 작은 예제와 엔진 결과를 대조한다."""

from __future__ import annotations

import datetime as dt

import pytest

from arbiter.contracts import Condition, EventRule, Factor, RankRule, Universe
from arbiter.engine.costs import Costs
from arbiter.engine.panel import build_panel
from arbiter.engine.simulate import simulate

from .conftest import make_market

FREE = Costs({"version": 0, "sell_tax": [{"from": "2000-01-01", "KOSPI": 0.0, "KOSDAQ": 0.0}], "etf_sell_tax": 0.0,
              "commission_per_side": 0.0, "slippage_per_side": {"stock": 0.0, "etf": 0.0}})
PAID = Costs({"version": 0, "sell_tax": [{"from": "2000-01-01", "KOSPI": 0.002, "KOSDAQ": 0.002}], "etf_sell_tax": 0.0,
              "commission_per_side": 0.0, "slippage_per_side": {"stock": 0.001, "etf": 0.0}})
CLOSE = Factor(kind="close")


def breakout(n=2, hold=2, slots=1, **kw) -> EventRule:
    return EventRule(entry=[Condition(left=CLOSE, op=">", right=Factor(kind="highest_close", n=n))], hold_days=hold,
                     max_positions=slots, priority=Factor(kind="trading_value", n=1), **kw)


def run(table, rule, costs=FREE, first=1):
    market = make_market(table)
    panel = build_panel(market, Universe(count=10), market.prices["date"].max())
    return simulate(panel, rule, costs, first, len(panel.dates) - 1), panel


def test_breakout_buys_next_open_and_sells_after_two_days():
    # 3일째(번호 2) 종가 110이 앞 이틀 최고 100을 넘음. 4일째 시가 112에 사서 이틀 뒤 6일째 시가 126에 판다
    table = {"000010": [(100, 100), (100, 100), (101, 110), (112, 120), (121, 125), (126, 130), (131, 90)]}
    result, _ = run(table, breakout())
    trade = result.trades[0]
    assert (trade.bought, trade.sold, trade.buy_price, trade.sell_price) == (3, 5, 112, 126)
    # 산 날의 종가 평가: 120/112. 판 뒤: 126/112
    assert result.equity[3] == pytest.approx(120 / 112)
    assert result.equity[5] == pytest.approx(126 / 112)


def test_cost_is_charged_on_both_sides():
    table = {"000010": [(100, 100), (100, 100), (101, 110), (112, 120), (121, 125), (126, 80), (80, 80)]}
    result, _ = run(table, breakout(), PAID)
    amount = 1 / 1.001  # 현금 1로 살 수 있는 금액 (매수 비용 0.1%)
    assert result.equity[-1] == pytest.approx(amount * 126 / 112 * (1 - 0.003))  # 매도 비용 0.1% + 세금 0.2%


def test_split_does_not_look_like_a_crash():
    # 5대 1 분할: 종가 500 다음 날 기준가 100. 분할 전후로 신호와 수익이 이어져야 한다
    table = {"000010": [(500, 500), (500, 500), (505, 550), (112, 120, 110), (121, 125), (126, 130), (131, 90)]}
    result, _ = run(table, breakout())
    assert result.equity[5] == pytest.approx(126 / 112)
    assert len([t for t in result.trades if t.reason == "stop_loss"]) == 0


def test_halted_stock_is_not_bought_and_sale_waits():
    table = {"000010": [(100, 100), (100, 100), (101, 110), "halt", (121, 125), (126, 130)]}
    result, _ = run(table, breakout(hold=5))
    # 신호 다음 날 거래정지라 그 주문은 버린다. 5일째 종가 125가 다시 신고가라 6일째에 산다
    assert result.skipped_halted == 1
    assert result.equity[4] == 1.0
    table = {"000010": [(100, 100), (100, 100), (101, 110), (112, 120), (121, 125), "halt", (140, 141)]}
    result, _ = run(table, breakout())
    assert (result.trades[0].sold, result.trades[0].sell_price) == (6, 140)


def test_limit_up_open_cannot_be_bought_and_limit_down_cannot_be_sold():
    table = {"000010": [(100, 100), (100, 100), (101, 110), (143, 143), (143, 100), (100, 100)]}
    result, _ = run(table, breakout())
    # 4일째는 상한가(110의 +30%)로 시작해 못 산다. 그날 종가가 다시 신고가라 5일째 시가 143에 산다
    assert result.skipped_limit == 1
    assert result.equity[3] == 1.0
    assert result.equity[4] == pytest.approx(100 / 143)
    table = {"000010": [(100, 100), (100, 100), (101, 110), (112, 120), (121, 125), (87.5, 87.5), (80, 80)]}
    result, _ = run(table, breakout())
    assert (result.trades[0].sold, result.trades[0].sell_price) == (6, 80)


def test_delisted_stock_is_settled_at_last_close():
    table = {"000010": [(100, 100), (100, 100), (101, 110), (112, 120), (60, 30), None, None],
             "000020": [(10, 10)] * 7}
    result, _ = run(table, breakout(hold=20))
    assert result.delisted == 1 and result.trades[0].reason == "delisted"
    assert result.equity[-1] == pytest.approx(30 / 112)


def test_stop_loss_uses_close_and_fills_next_open():
    table = {"000010": [(100, 100), (100, 100), (101, 110), (100, 95), (94, 89), (88, 87), (87, 87)]}
    result, _ = run(table, breakout(hold=50, stop_loss=0.1))
    assert (result.trades[0].reason, result.trades[0].sold, result.trades[0].sell_price) == ("stop_loss", 5, 88)


def test_priority_fills_limited_slots():
    up = [(100, 100), (100, 100), (101, 110), (112, 120), (121, 125)]
    table = {"000010": up, "000020": [(o * 10, c * 10) for o, c in up]}  # 거래대금은 둘째가 10배
    result, panel = run(table, breakout(hold=2))
    assert result.positions[2] == 1
    assert {t.code for t in result.trades} <= {"000020"}


def test_monthly_rank_holds_the_winner():
    days = [dt.date(2021, 1, 27), dt.date(2021, 1, 28), dt.date(2021, 1, 29), dt.date(2021, 2, 1), dt.date(2021, 2, 2)]
    market = make_market({"000010": [(100, 100), (100, 110), (110, 120), (120, 126), (126, 132)],
                          "000020": [(100, 100), (100, 90), (90, 80), (80, 88), (88, 96)]}, days=days)
    panel = build_panel(market, Universe(count=10), days[-1])
    rule = RankRule(by=Factor(kind="return", n=1), order="high", top_n=1, rebalance="monthly")
    result = simulate(panel, rule, FREE, 2, 4)
    # 첫날 신호(28일 종가)는 000010, 29일 시가 110에 산다. 2월 1일에도 000010이라 그대로 든다
    assert result.equity[-1] == pytest.approx(132 / 110)
    assert result.trades == []


def test_equal_weight_benchmark():
    market = make_market({"000010": [(100, 100), (100, 110), (110, 121)], "000020": [(50, 50), (50, 50), (50, 25)]})
    panel = build_panel(market, Universe(count=10), market.prices["date"].max())
    result = simulate(panel, None, FREE, 1, 2)
    assert result.equity[1] == pytest.approx(0.5 * 1.1 + 0.5)
    assert result.equity[2] == pytest.approx(0.5 * 1.21 + 0.5 * 0.5)


def test_sell_tax_follows_the_calendar():
    import numpy as np

    costs = Costs.load()
    tax = lambda d, m: float(costs.sell(d, np.array(m))) - float(costs.buy(np.array(m)))  # noqa: E731
    assert tax(dt.date(2020, 6, 1), "KOSPI") == pytest.approx(0.0025)
    assert tax(dt.date(2022, 12, 29), "KOSDAQ") == pytest.approx(0.0023)
    assert tax(dt.date(2025, 3, 3), "KOSPI") == pytest.approx(0.0015)
    assert tax(dt.date(2026, 1, 2), "KOSDAQ") == pytest.approx(0.0020)
    assert tax(dt.date(2026, 1, 2), "ETF") == 0.0
