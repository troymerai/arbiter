"""에이전트 흐름이 부르는 백테스트. 진짜와 가짜가 같은 모양이다."""

from __future__ import annotations

import datetime as dt
from functools import lru_cache
from typing import Protocol

from arbiter.contracts import BacktestResult, StrategySpec
from arbiter.engine.checks import Bench, CheckResult, run_checks
from arbiter.engine.evaluate import _bounds, evaluate
from arbiter.engine.panel import build_panel
from arbiter.market.clean import segment
from arbiter.market.store import Market


class Backtester(Protocol):
    def evaluate(self, spec: StrategySpec, trial_count: int) -> BacktestResult: ...
    def checks(self, spec: StrategySpec, names: list[str]) -> dict[str, CheckResult]: ...


class SegmentBacktester:
    """한 구간(기본은 확인 구간)만 본다. 넘겨받은 시세에 보면 안 되는 구간이 있으면 거부한다."""

    def __init__(self, market: Market, name: str = "confirm", start: dt.date | None = None,
                 end: dt.date | None = None):
        sealed_from = segment("sealed")[0]
        if market.prices["date"].max() >= sealed_from and name != "sealed":
            raise PermissionError("봉인 구간이 섞인 시세로는 확인 구간 검증을 할 수 없습니다")
        if name == "dev" and market.prices["date"].max() > segment("dev")[1]:
            raise PermissionError("탐색에는 탐색 구간까지만 담은 시세를 씁니다")
        begin, finish = segment(name) if name in ("dev", "confirm") else (start, end)
        self.market, self.name = market, name
        self.start, self.end = start or begin, end or finish
        self._panel = lru_cache(maxsize=2)(lambda universe: build_panel(market, universe, self.end))

    def evaluate(self, spec: StrategySpec, trial_count: int) -> BacktestResult:
        return evaluate(spec, self.market, self.name, self.start, self.end, trial_count, self._panel(spec.universe))

    def checks(self, spec: StrategySpec, names: list[str]) -> dict[str, CheckResult]:
        panel = self._panel(spec.universe)
        return run_checks(names, Bench.make(spec, panel, *_bounds(panel, self.start, self.end)))
