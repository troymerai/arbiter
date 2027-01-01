"""전략 명세 하나를 관문까지 돌린다. 숫자와 판정은 모두 여기서 나온다."""

from __future__ import annotations

import datetime as dt
import hashlib
import math

import numpy as np
import polars as pl

from arbiter.contracts import (
    BacktestResult,
    Condition,
    EventRule,
    Factor,
    GateOutcome,
    GateResult,
    RankRule,
    RunResult,
    StrategySpec,
)
from arbiter.engine import metrics
from arbiter.engine.costs import Costs
from arbiter.engine.panel import Panel, build_panel
from arbiter.engine.simulate import Run, simulate
from arbiter.market.store import Market
from arbiter.settings import load_config

Rule = EventRule | RankRule


# ------------------------------------------------------------ 규칙 바꿔 보기


def simple_version(rule: Rule) -> Rule:
    """추가 조건, 손절, 익절을 뺀 핵심 규칙."""
    if isinstance(rule, EventRule):
        return rule.model_copy(update={"entry": rule.entry[:1], "stop_loss": None, "take_profit": None})
    return rule.model_copy(update={"filters": []})


def neighbors(rule: Rule, step: float) -> list[tuple[str, Rule]]:
    """숫자 하나씩만 앞뒤로 step 비율만큼 바꾼 규칙들."""
    out: list[tuple[str, Rule]] = []

    def vary(label: str, value: float, apply, integer: bool = True, low: float = 1) -> None:
        seen = {value}
        for sign in (-1, 1):
            new = value * (1 + sign * step)
            if integer:
                new = max(int(low), round(new))
                if new == value:
                    new = value + sign
            if new in seen or new < low:
                continue
            seen.add(new)
            try:
                out.append((f"{label} {value} -> {round(new, 4)}", apply(new)))
            except ValueError:
                continue

    def with_factor(f: Factor, **kw) -> Factor:
        return Factor(**(f.model_dump() | kw))

    def conditions(field: str) -> None:
        items: list[Condition] = getattr(rule, field)
        for k, cond in enumerate(items):
            for side in ("left", "right"):
                f = getattr(cond, side)

                def put(new_side, k=k, side=side, cond=cond):
                    new = [*items]
                    new[k] = cond.model_copy(update={side: new_side})
                    return type(rule).model_validate(rule.model_dump() | {field: [c.model_dump() for c in new]})

                if isinstance(f, Factor):
                    if f.n and f.n > 1:
                        vary(f"{field}[{k}].{side}.{f.kind}.n", f.n, lambda v, f=f, put=put: put(with_factor(f, n=v)))
                elif f != 0:
                    vary(f"{field}[{k}].{side}", f, put, integer=False, low=-math.inf)

    def top(name: str, integer: bool = True, low: float = 1) -> None:
        value = getattr(rule, name)
        if value is not None:
            vary(name, value, lambda v: type(rule).model_validate(rule.model_dump() | {name: v}), integer, low)

    if isinstance(rule, EventRule):
        conditions("entry")
        conditions("exit")
        top("hold_days")
        top("max_positions")
        top("stop_loss", False, 0)
        top("take_profit", False, 0)
    else:
        if rule.by.n and rule.by.n > 1:
            vary(f"by.{rule.by.kind}.n", rule.by.n,
                 lambda v: rule.model_copy(update={"by": with_factor(rule.by, n=v)}))
        if rule.by.skip:
            vary("by.skip", rule.by.skip, lambda v: rule.model_copy(update={"by": with_factor(rule.by, skip=v)}), low=0)
        top("top_n")
        conditions("filters")
    return out


# ------------------------------------------------------------ 실행과 관문


def _riskfree(market: Market, dates: list[dt.date]) -> np.ndarray:
    """그날 쓸 금리는 전 거래일까지 발표된 값이다."""
    frame = pl.DataFrame({"date": dates}).sort("date").join_asof(
        market.riskfree.sort("date"), on="date", strategy="backward", allow_exact_matches=False)
    return frame["rate"].fill_null(strategy="backward").fill_null(0.0).to_numpy()


def _bounds(panel: Panel, start: dt.date, end: dt.date) -> tuple[int, int]:
    first = next(i for i, d in enumerate(panel.dates) if d >= start)
    last = max(i for i, d in enumerate(panel.dates) if d <= end)
    return max(first, 1), last


def _summary(label: str, note: str, mult: float, mine: Run, bench: Run, panel: Panel, rf: np.ndarray,
             last: int) -> RunResult:
    days = panel.dates[mine.first : last + 1]
    begin = panel.dates[mine.first - 1]
    a = metrics.compute(mine.equity, rf, begin, days[-1])
    b = metrics.compute(bench.equity, rf, begin, days[-1])
    ya, yb = (metrics.yearly_returns(x.equity, days) for x in (mine, bench))
    span = max((days[-1] - begin).days, 1) / 365.25
    return RunResult(
        label=label, note=note, cost_multiplier=mult, strategy=a, benchmark=b, excess_cagr=a.cagr - b.cagr,
        trades=len(mine.trades), years_with_trades=len({panel.dates[t.bought].year for t in mine.trades}),
        turnover_per_year=mine.traded_value / 2 / span,
        average_positions=float(np.mean(mine.positions)) if mine.positions else 0.0, cost_paid=mine.cost,
        skipped_halted=mine.skipped_halted, skipped_limit=mine.skipped_limit, delisted_exits=mine.delisted,
        delisted_exits_while_halted=mine.delisted_halted, yearly={y: (ya[y], yb[y]) for y in ya},
    )


def judge(runs: dict[str, RunResult], extra: np.ndarray, trials: int, cfg: dict) -> list[GateResult]:
    """반박 해소와 봉인 구간을 뺀 관문 여섯 개. 관문의 숫자는 config에서만 온다."""
    g, base = cfg["gates"], runs["base"]
    out: list[GateResult] = []

    def add(name: str, ok: bool, value: float, threshold: float, detail: str, fail: str | None = None) -> None:
        bad = GateOutcome(fail or g[name]["on_fail"])
        out.append(GateResult(gate=name, outcome=GateOutcome.passed if ok else bad, value=value,
                              threshold=threshold, detail=detail))

    s = g["min_sample"]
    add("min_sample", base.trades >= s["min_trades"] and base.years_with_trades >= s["min_years"], base.trades,
        s["min_trades"], f"매매 {base.trades}건, {base.years_with_trades}개 연도에서 발생")
    c, stress = g["after_cost"], runs["cost_x2"]
    worst = min(base.excess_cagr, stress.excess_cagr)
    add("after_cost", worst > c["min_excess_cagr"], worst, c["min_excess_cagr"],
        f"연 초과 성과: 기본 비용 {base.excess_cagr:+.2%}, 비용 2배 {stress.excess_cagr:+.2%}")
    d = g["deflated_sharpe"]
    prob = metrics.deflated_sharpe(extra, trials)
    add("deflated_sharpe", prob >= d["min_probability"], prob, d["min_probability"],
        f"같은 계열 시도 {trials}번 반영" if trials > 1 else "같은 계열의 첫 시도라 횟수로 깎은 것은 없음",
        d["on_fail_if_excess_positive"] if base.excess_cagr > 0 else d["on_fail"])
    near = [r for k, r in runs.items() if k.startswith("neighbor_")]
    share = sum(r.excess_cagr > 0 for r in near) / len(near) if near else 0.0
    add("param_neighbors", share >= g["param_neighbors"]["min_share_positive"], share,
        g["param_neighbors"]["min_share_positive"], f"이웃 {len(near)}개 가운데 초과 성과가 플러스인 비율")
    simple = runs["simple"].excess_cagr
    add("simple_version", simple > g["simple_version"]["min_excess_cagr"], simple,
        g["simple_version"]["min_excess_cagr"], "추가 조건, 손절, 익절을 뺀 핵심 규칙의 연 초과 성과")
    gaps = {y: math.log1p(max(a, -0.999)) - math.log1p(max(b, -0.999)) for y, (a, b) in base.yearly.items()}
    best = max(gaps, key=gaps.get)  # type: ignore[arg-type]
    left = sum(v for y, v in gaps.items() if y != best)
    add("best_year_out", left > g["best_year_out"]["min_excess"], left, g["best_year_out"]["min_excess"],
        f"초과 성과가 가장 컸던 {best}년을 뺀 나머지 기간에 비교 기준보다 더 불어난 정도")
    return out


def decide(gates: list[GateResult]) -> str:
    """표본 부족은 보류가 먼저다. 그다음은 기각, 보류, 통과 순서."""
    by = {g.gate: g.outcome for g in gates}
    if by.get("min_sample") == GateOutcome.hold:
        return "hold"
    if GateOutcome.rejected in by.values():
        return "reject"
    return "hold" if GateOutcome.hold in by.values() else "pass"


def evaluate(spec: StrategySpec, market: Market, segment: str, start: dt.date, end: dt.date,
             trial_count: int = 1, panel: Panel | None = None) -> BacktestResult:
    gates_cfg = load_config("gates.v1.yaml")
    panel = panel or build_panel(market, spec.universe, end)
    first, last = _bounds(panel, start, end)
    rf = _riskfree(market, panel.dates[first : last + 1])
    normal = Costs.load()
    double = Costs.load(gates_cfg["gates"]["after_cost"]["stress_cost_multiplier"])
    bench = {1.0: simulate(panel, None, normal, first, last), double.multiplier: simulate(panel, None, double, first, last)}

    def go(label: str, rule: Rule, costs: Costs, note: str = "") -> tuple[RunResult, Run]:
        run = simulate(panel, rule, costs, first, last)
        return _summary(label, note, costs.multiplier, run, bench[costs.multiplier], panel, rf, last), run

    runs: dict[str, RunResult] = {}
    runs["base"], base = go("base", spec.rule, normal)
    runs["cost_x2"], _ = go("cost_x2", spec.rule, double, "비용 2배")
    core = simple_version(spec.rule)
    runs["simple"] = runs["base"].model_copy(update={"label": "simple", "note": "핵심 규칙과 같음"}) \
        if core == spec.rule else go("simple", core, normal, "핵심 규칙만")[0]
    for k, (note, rule) in enumerate(neighbors(spec.rule, gates_cfg["gates"]["param_neighbors"]["step"])):
        runs[f"neighbor_{k:02d}"], _ = go(f"neighbor_{k:02d}", rule, normal, note)
    extra = metrics.daily_returns(base.equity) - rf / metrics.YEAR
    days = panel.dates[first - 1 : last + 1]
    data = market.version_for(spec.factors())
    key = f"{spec.rule_hash()}|{segment}|{start}|{end}|{data}|{gates_cfg['version']}|{normal.version}"
    return BacktestResult(
        result_id=f"bt-{hashlib.sha256(key.encode()).hexdigest()[:12]}", rule_hash=spec.rule_hash(),
        segment=segment, start=panel.dates[first], end=panel.dates[last], data_version=data,
        gates_version=gates_cfg["version"], costs_version=normal.version, runs=runs,
        gates=judge(runs, extra, trial_count, gates_cfg), trial_count=trial_count,
        equity=[(d, float(a), float(b)) for d, a, b in zip(days, base.equity, bench[1.0].equity, strict=True)],
    )
