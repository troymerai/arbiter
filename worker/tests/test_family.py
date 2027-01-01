"""계열은 코드가 정한다. 이름이나 숫자를 바꿔 내도 시도 횟수를 숨길 수 없다."""

from __future__ import annotations

import json

import pytest

from arbiter.contracts import StrategySpec
from arbiter.family import FAMILY_KO, family_of, with_family
from arbiter.settings import REPO

from .specs import spec

EXAMPLES = sorted((REPO / "contracts/examples").glob("strategy-spec.*.json"))


def f(kind, n=None, **kw):
    return {"kind": kind, "n": n, **kw}


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.stem)
def test_first_five_strategies_keep_their_families(path):
    made = StrategySpec.model_validate(json.loads(path.read_text(encoding="utf-8")))
    assert family_of(made) == made.family


@pytest.mark.parametrize("entry, family", [
    ([(f("close"), ">", f("highest_close", 60))], "new_high_breakout"),
    ([(f("volume_ratio", 20), ">", 3), (f("close"), ">=", f("highest_close", 20))], "new_high_breakout"),
    ([(f("highest_close", 60), "<", f("close"))], "new_high_breakout"),
    ([(f("close"), "<", f("lowest_close", 20))], "new_low_reversal"),
    ([(f("close"), "cross_above", f("sma", 60))], "ma_trend"), ([(f("sma", 60), "cross_below", f("sma", 20))], "ma_trend"),
    ([(f("sma", 60), "<", f("close"))], "ma_trend"), ([(f("close"), "<", f("sma", 20))], "ma_reversal"),
    ([(f("sma", 5), "cross_below", f("sma", 20))], "ma_reversal"), ([(f("return", 10), "<", -0.15)], "short_term_reversal"),
    ([(f("return", 250), "<", -0.3)], "long_term_reversal"), ([(f("return", 1), ">", 0.05)], "momentum"),
    ([(f("volume_ratio", 5), ">", 2)], "volume_signal")])
def test_small_changes_stay_in_the_family(entry, family):
    rule = {"type": "event", "hold_days": 5, "entry": [{"left": a, "op": op, "right": b} for a, op, b in entry]}
    assert family_of(spec(rule)) == family


def test_the_name_written_by_the_member_is_ignored():
    raw = json.loads(EXAMPLES[0].read_text(encoding="utf-8")) | {"family": "brand_new_idea"}
    made = StrategySpec.model_validate(raw)
    fixed = with_family(made)
    assert fixed.family in FAMILY_KO and fixed.family != made.family and fixed.rule_hash() == made.rule_hash()
