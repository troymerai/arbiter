from __future__ import annotations

import numpy as np
import pytest

from arbiter.engine.checks import CATALOG, Bench, run_checks
from arbiter.engine.panel import build_panel

from .specs import MOMENTUM, RULES, spec


@pytest.mark.parametrize("name", RULES)
def test_every_check_runs_and_is_repeatable(random_market, name):
    s = spec(RULES[name])
    panel = build_panel(random_market, s.universe, random_market.prices["date"].max())
    bench = Bench.make(s, panel, 700, 1100)
    names = [n for n in CATALOG if n != "random_pick"] + (["random_pick"] if name in ("breakout", "momentum") else [])
    out = run_checks(names, bench)
    assert set(out) == set(names)
    for r in out.values():
        assert all(np.isfinite(v) for v in r.numbers.values()), r
        assert all(k.startswith(f"check.{r.name}.") for k in r.ids())
    assert run_checks(["execution_delay"], bench)["execution_delay"] == out["execution_delay"]


def test_unknown_check_is_refused(random_market):
    s = spec(MOMENTUM)
    panel = build_panel(random_market, s.universe, random_market.prices["date"].max())
    with pytest.raises(KeyError):
        run_checks(["sealed_peek"], Bench.make(s, panel, 700, 800))


def test_random_pick_judges_skill_without_costs(random_market):
    """무작위 전략은 종목을 더 자주 바꾼다. 비용까지 넣고 비교하면 실력이 없어도 이긴 것처럼 보인다."""
    s = spec(MOMENTUM)
    panel = build_panel(random_market, s.universe, random_market.prices["date"].max())
    bench = Bench.make(s, panel, 700, 1100)
    numbers = run_checks(["random_pick"], bench)["random_pick"].numbers
    assert numbers["own_cagr_before_cost"] > bench.growth(bench.base)


@pytest.mark.parametrize("name", RULES)
def test_asking_if_the_edge_survives_needs_an_edge(random_market, name):
    """처음부터 비교 기준에 진 전략에 "상위 종목을 빼도 성과가 남는가"를 물으면 답이 뜻을 잃는다."""
    s = spec(RULES[name])
    panel = build_panel(random_market, s.universe, random_market.prices["date"].max())
    bench = Bench.make(s, panel, 700, 1100)
    out = run_checks(["top_names_removed", "market_beta"], bench)
    assert out["top_names_removed"].moot == (bench.growth(bench.base) <= bench.growth(bench.market))
    assert not out["market_beta"].moot
