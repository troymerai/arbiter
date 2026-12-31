from __future__ import annotations

import datetime as dt

from arbiter.contracts import Condition, EventRule, Factor, RankRule, StrategySpec, Universe

CLOSE = Factor(kind="close")


def spec(rule, name="시험", count=30) -> StrategySpec:
    return StrategySpec(name=name, family="test_family", source="classic", original_text="시험용", rule=rule,
                        universe=Universe(count=count), rule_fixed_on=dt.date(2026, 12, 31),
                        tuned_on_past_results=False)


BREAKOUT = EventRule(entry=[Condition(left=CLOSE, op=">", right=Factor(kind="highest_close", n=60))], hold_days=20,
                     max_positions=10)
TREND = EventRule(
    entry=[Condition(left=Factor(kind="sma", n=10), op="cross_above", right=Factor(kind="sma", n=40))],
    exit=[Condition(left=Factor(kind="sma", n=10), op="<", right=Factor(kind="sma", n=40))], max_positions=10)
MOMENTUM = RankRule(by=Factor(kind="return", n=120, skip=20), order="high", top_n=8, rebalance="monthly")
REVERSAL = RankRule(by=Factor(kind="return", n=5), order="low", top_n=8, rebalance="weekly",
                    filters=[Condition(left=CLOSE, op=">", right=Factor(kind="sma", n=60))])
RULES = {"breakout": BREAKOUT, "trend": TREND, "momentum": MOMENTUM, "reversal": REVERSAL}
