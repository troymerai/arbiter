"""공통 관문 말고 더 볼 수 있는 검사 목록.

에이전트는 이 목록의 이름만 고를 수 있다. 계산과 '의심스러움' 표시는 코드가 한다.
모두 확인 구간의 자료만 쓴다.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from arbiter.contracts import EventRule, RankRule, StrategySpec
from arbiter.engine.costs import Costs
from arbiter.engine.metrics import cagr, daily_returns
from arbiter.engine.panel import Panel, _lag
from arbiter.engine.simulate import Run, simulate


@dataclass(frozen=True)
class CheckResult:
    name: str
    suspicious: bool
    summary: str
    numbers: dict[str, float]
    moot: bool = False  # 기본 규칙부터 비교 기준에 져서, "그래도 성과가 남는가"를 물을 수 없다

    def ids(self) -> dict[str, float]:
        return {f"check.{self.name}.{k}": v for k, v in self.numbers.items()}


@dataclass
class Bench:
    """검사들이 함께 쓰는 기본 실행."""

    spec: StrategySpec
    panel: Panel
    first: int
    last: int
    costs: Costs
    base: Run
    market: Run

    @classmethod
    def make(cls, spec: StrategySpec, panel: Panel, first: int, last: int) -> Bench:
        costs = Costs.load()
        return cls(spec, panel, first, last, costs, simulate(panel, spec.rule, costs, first, last),
                   simulate(panel, None, costs, first, last))

    def growth(self, run: Run) -> float:
        return cagr(run.equity, self.panel.dates[self.first - 1], self.panel.dates[self.last])

    def excess(self, panel: Panel | None = None, rule=None, **kw) -> float:
        p = panel or self.panel
        mine = simulate(p, rule or self.spec.rule, self.costs, self.first, self.last, **kw)
        return self.growth(mine) - self.growth(self.market)


def _swap(panel: Panel, **kw) -> Panel:
    return dataclasses.replace(panel, **kw)


class _Late(Panel):
    """모든 지표를 하루 늦게 보는 자료."""

    def factor(self, f):
        return _lag(super().factor(f), 1)


def execution_delay(b: Bench) -> CheckResult:
    late = _Late(**{f.name: getattr(b.panel, f.name) for f in dataclasses.fields(Panel)})
    value = b.excess(late)
    return CheckResult("execution_delay", value <= 0, "신호를 하루 늦게 따라 했을 때의 연 초과 성과",
                       {"excess_cagr": value})


def regime_split(b: Bench) -> CheckResult:
    mine, market = daily_returns(b.base.equity), daily_returns(b.market.equity)
    months = np.array([d.year * 12 + d.month for d in b.panel.dates[b.first : b.last + 1]])
    up, down = [], []
    for m in np.unique(months):
        a, c = (float(np.prod(1 + x[months == m]) - 1) for x in (mine, market))
        (up if c > 0 else down).append(a - c)
    u, d = float(np.mean(up)) if up else 0.0, float(np.mean(down)) if down else 0.0
    return CheckResult("regime_split", min(u, d) <= 0, "비교 기준이 오른 달과 내린 달의 월평균 초과 성과",
                       {"up_months": len(up), "down_months": len(down), "up_excess": u, "down_excess": d})


def subperiods(b: Bench) -> CheckResult:
    mine, market = b.base.equity, b.market.equity
    mid = len(mine) // 2
    parts = [math.log(mine[j] / mine[i]) - math.log(market[j] / market[i]) for i, j in ((0, mid), (mid, len(mine) - 1))]
    return CheckResult("subperiods", min(parts) <= 0, "기간을 반으로 나눴을 때 각각 비교 기준보다 더 불어난 정도",
                       {"first_half": parts[0], "second_half": parts[1]})


def large_caps_only(b: Bench) -> CheckResult:
    """그날 거래대금이 종목군의 가운데보다 큰 종목만 남긴다."""
    p = b.panel
    value = np.where(p.member, np.nan_to_num(p.value), np.nan)
    with np.errstate(all="ignore"):
        middle = np.nanmedian(np.where(p.member.any(axis=1)[:, None], value, 0.0), axis=1)
    big = _swap(p, member=p.member & (np.nan_to_num(p.value) >= middle[:, None]))
    result = b.excess(big)
    return CheckResult("large_caps_only", result <= 0, "거래가 활발한 절반의 종목만 썼을 때의 연 초과 성과",
                       {"excess_cagr": result})


def top_names_removed(b: Bench) -> CheckResult:
    """가장 많이 벌어 준 5종목을 빼고 다시 돌린다."""
    best = [i for i in np.argsort(-b.base.gain, kind="stable")[:5] if b.base.gain[i] > 0]
    drop = np.zeros(len(b.panel.codes), bool)
    drop[best] = True
    result = b.excess(_swap(b.panel, member=b.panel.member & ~drop))
    return CheckResult("top_names_removed", result <= 0, "가장 많이 번 5종목을 뺐을 때의 연 초과 성과",
                       {"excess_cagr": result, "removed": len(best)})


def delisting_zero(b: Bench) -> CheckResult:
    result = b.excess(delist_recovery=0.0)
    return CheckResult("delisting_zero", result <= 0, "상장폐지된 종목에서 한 푼도 못 건졌다고 볼 때의 연 초과 성과",
                       {"excess_cagr": result, "delisted_exits": b.base.delisted})


def capacity(b: Bench, capital: float = 1e9) -> CheckResult:
    """10억 원을 굴릴 때, 한 번 살 금액이 그 종목 하루 거래대금의 1%를 넘는 매매의 비율."""
    rule = b.spec.rule
    slots = rule.max_positions if isinstance(rule, EventRule) else rule.top_n
    index = {c: i for i, c in enumerate(b.panel.codes)}
    ratio = [capital / slots / max(float(np.nanmean(b.panel.value[max(t.bought - 20, 0) : t.bought, index[t.code]])), 1)
             for t in b.base.trades]
    over = float(np.mean([r > 0.01 for r in ratio])) if ratio else 0.0
    return CheckResult("capacity", over > 0.1, "10억 원일 때 하루 거래대금의 1%를 넘게 사는 매매의 비율",
                       {"share_over_1pct": over})


def random_pick(b: Bench, draws: int = 40) -> CheckResult:
    """신호나 순위 대신 아무 종목이나 같은 수만큼 산 전략들과 비교한다. 상위 5% 안에 못 들면 우연과 구별되지 않는다.

    무작위 전략은 종목을 더 자주 바꿔 비용을 더 낸다. 고르는 실력만 보려고 양쪽 다 비용을 빼지 않고 비교한다.
    신호가 자리보다 많은 날 무엇부터 사는지(priority)도 무작위다. 시장 전체의 신호는 모든 종목에 한꺼번에 뜨므로,
    이 순서를 그대로 두면 무작위 전략이 원래 전략과 똑같아진다.
    """
    rng = np.random.default_rng(20261231)
    p, rule, free = b.panel, b.spec.rule, Costs.load(0.0)
    together = np.logical_and.reduce([p.condition(c) for c in rule.entry]) if isinstance(rule, EventRule) else None
    results = []
    for _ in range(draws):
        noise = rng.random(p.shape)

        class Shuffled(Panel):
            def factor(self, f, noise=noise):
                return noise if f == (rule.by if isinstance(rule, RankRule) else rule.priority) else super().factor(f)

            def condition(self, c, noise=noise):
                if isinstance(rule, RankRule) or c not in rule.entry:
                    return p.condition(c)  # 파는 조건과 거르는 조건은 원래 값으로 본다
                hit = together  # 모든 조건을 함께 채운 종목 수. 같은 날 같은 수만큼, 종목만 무작위로
                pool = np.where(self.member, noise, 2.0)
                order = np.argsort(pool, axis=1)
                rank = np.empty_like(order)
                np.put_along_axis(rank, order, np.arange(p.shape[1])[None, :].repeat(p.shape[0], 0), axis=1)
                out = rank < (hit & self.member).sum(axis=1)[:, None]
                return out & self.member

        fake = Shuffled(**{f.name: getattr(p, f.name) for f in dataclasses.fields(Panel)})
        results.append(b.growth(simulate(fake, rule, free, b.first, b.last)))
    mine = b.growth(simulate(p, rule, free, b.first, b.last))
    better = float(np.mean([mine > r for r in results]))
    return CheckResult("random_pick", better < 0.95,
                       "아무 종목이나 같은 수만큼 산 전략보다 나은 비율(양쪽 다 비용을 빼기 전)",
                       {"beats_share": better, "draws": draws, "own_cagr_before_cost": mine,
                        "random_mean_cagr": float(np.mean(results))})


def market_beta(b: Bench) -> CheckResult:
    mine, market = daily_returns(b.base.equity), daily_returns(b.market.equity)
    beta = float(np.cov(mine, market)[0, 1] / market.var(ddof=1))
    alpha = float((mine.mean() - beta * market.mean()) * 252)
    return CheckResult("market_beta", alpha <= 0, "비교 기준의 움직임으로 설명되는 몫(베타)과 남는 연 수익(알파)",
                       {"beta": beta, "alpha": alpha})


CATALOG: dict[str, tuple[Callable[[Bench], CheckResult], str]] = {
    "execution_delay": (execution_delay, "신호를 하루 늦게 따라 해도 성과가 남는가"),
    "regime_split": (regime_split, "오른 달과 내린 달 모두에서 비교 기준을 이기는가"),
    "subperiods": (subperiods, "기간을 반으로 나눠도 양쪽에서 이기는가"),
    "large_caps_only": (large_caps_only, "거래가 활발한 종목만 써도 성과가 남는가"),
    "top_names_removed": (top_names_removed, "가장 많이 번 5종목을 빼도 성과가 남는가"),
    "delisting_zero": (delisting_zero, "상장폐지 종목을 전액 손실로 봐도 성과가 남는가"),
    "capacity": (capacity, "10억 원을 굴려도 거래대금에 비해 무리가 없는가"),
    "random_pick": (random_pick, "신호나 순위 대신 아무 종목이나 같은 수만큼 산 것보다 확실히 나은가"),
    "market_beta": (market_beta, "시장을 따라 오른 몫을 빼도 남는 수익이 있는가"),
}


STILL_THERE = {"execution_delay", "large_caps_only", "top_names_removed", "delisting_zero"}


def run_checks(names: list[str], bench: Bench) -> dict[str, CheckResult]:
    unknown = [n for n in names if n not in CATALOG]
    if unknown:
        raise KeyError(f"목록에 없는 검사: {unknown}")
    found = {n: CATALOG[n][0](bench) for n in dict.fromkeys(names)}
    if STILL_THERE & found.keys() and bench.growth(bench.base) <= bench.growth(bench.market):
        found |= {n: dataclasses.replace(c, moot=True) for n, c in found.items() if n in STILL_THERE}
    return found
