"""Python과 Java가 함께 읽는 약속: 전략 명세, 백테스트 결과, 판결 보고서.

여기가 원본이고 contracts/schemas/*.json은 여기서 만들어 낸다 (python -m arbiter.contracts).
"""

from __future__ import annotations

import hashlib
import json
from datetime import date
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# ---------------------------------------------------------------- 전략 명세

Lookback = Annotated[int, Field(ge=1, le=500)]


class Factor(Model):
    """그날 종가까지의 자료로만 계산되는 값. 목록에 없는 것은 '아직 검증할 수 없음'이다."""

    kind: Literal[
        "close",            # 종가 (수정)
        "sma",              # n일 이동평균
        "highest_close",    # 오늘을 뺀 직전 n일 최고 종가
        "lowest_close",     # 오늘을 뺀 직전 n일 최저 종가
        "return",           # skip일 전 종가 / (skip+n)일 전 종가 - 1
        "volatility",       # n일 일간 수익률의 표준편차
        "volume_ratio",     # 오늘 거래량 / 오늘을 뺀 직전 n일 평균 거래량
        "trading_value",    # n일 평균 거래대금 (원)
    ]
    n: Lookback | None = None
    skip: Annotated[int, Field(ge=0, le=60)] = 0

    @model_validator(mode="after")
    def _shape(self) -> Factor:
        if (self.kind == "close") != (self.n is None):
            raise ValueError(f"{self.kind}: n은 close에만 없어야 합니다")
        if self.skip and self.kind != "return":
            raise ValueError("skip은 return에만 씁니다")
        return self

    @property
    def warmup(self) -> int:
        return (self.n or 1) + self.skip + 1


class Condition(Model):
    left: Factor
    op: Literal[">", ">=", "<", "<=", "cross_above", "cross_below"]
    right: Factor | float


class Universe(Model):
    kind: Literal["kr_stock_top_cap", "kr_etf"] = "kr_stock_top_cap"
    count: Annotated[int, Field(ge=1, le=500)] = 300
    reconstitution: Literal["yearly_first_trading_day"] = "yearly_first_trading_day"


class EventRule(Model):
    """조건을 만족한 날 들어가고, 정한 날수나 조건으로 나온다."""

    type: Literal["event"] = "event"
    entry: Annotated[list[Condition], Field(min_length=1, max_length=5)]
    hold_days: Annotated[int, Field(ge=1, le=250)] | None = None
    exit: Annotated[list[Condition], Field(max_length=3)] = []
    stop_loss: Annotated[float, Field(gt=0, lt=1)] | None = None
    take_profit: Annotated[float, Field(gt=0, le=5)] | None = None
    max_positions: Annotated[int, Field(ge=1, le=100)] = 20
    priority: Factor = Factor(kind="trading_value", n=20)  # 자리가 모자랄 때 큰 순서

    @model_validator(mode="after")
    def _has_exit(self) -> EventRule:
        if self.hold_days is None and not self.exit:
            raise ValueError("나오는 규칙(보유 일수나 청산 조건)이 하나는 있어야 합니다")
        return self


class RankRule(Model):
    """정한 주기마다 순위를 매겨 위에서부터 담는다."""

    type: Literal["rank"] = "rank"
    by: Factor
    order: Literal["high", "low"]
    top_n: Annotated[int, Field(ge=1, le=500)]
    rebalance: Literal["weekly", "monthly"]
    filters: Annotated[list[Condition], Field(max_length=3)] = []


class StrategySpec(Model):
    spec_version: Literal["1"] = "1"
    name: Annotated[str, Field(min_length=1, max_length=80)]
    family: Annotated[str, Field(pattern=r"^[a-z0-9_]{2,40}$")]
    version: Annotated[int, Field(ge=1)] = 1
    source: Literal["classic", "human", "explorer"]
    original_text: Annotated[str, Field(min_length=1, max_length=2000)]
    universe: Universe = Universe()
    rule: Annotated[EventRule | RankRule, Field(discriminator="type")]
    execution: Literal["next_open"] = "next_open"
    weighting: Literal["equal"] = "equal"
    interpretations: list[Annotated[str, Field(max_length=300)]] = []
    rule_fixed_on: date
    tuned_on_past_results: bool

    def rule_hash(self) -> str:
        """성과에 영향을 주는 부분만으로 만든 지문. 이름이나 원문이 달라도 규칙이 같으면 같다."""
        core = self.model_dump(mode="json", include={"universe", "rule", "execution", "weighting"})
        return hashlib.sha256(json.dumps(core, sort_keys=True).encode()).hexdigest()[:16]


# ---------------------------------------------------------------- 백테스트 결과


class Metrics(Model):
    cagr: float
    volatility: float
    max_drawdown: float
    sharpe: float | None
    sortino: float | None
    total_return: float


class RunResult(Model):
    """백테스트 한 번. label은 base, cost_x2, simple, neighbor_00 같은 이름이다."""

    label: str
    note: str = ""
    cost_multiplier: float = 1.0
    strategy: Metrics
    benchmark: Metrics
    excess_cagr: float
    trades: int
    years_with_trades: int
    turnover_per_year: float
    average_positions: float
    cost_paid: float
    skipped_halted: int
    skipped_limit: int
    delisted_exits: int
    delisted_exits_while_halted: int
    yearly: dict[str, tuple[float, float]]  # 연도: (전략, 비교 기준)


class GateOutcome(StrEnum):
    passed = "pass"
    hold = "hold"
    rejected = "reject"
    not_run = "not_run"


class GateResult(Model):
    gate: str
    outcome: GateOutcome
    value: float | None = None
    threshold: float | None = None
    detail: str = ""


class BacktestResult(Model):
    result_version: Literal["1"] = "1"
    result_id: str
    rule_hash: str
    segment: Literal["dev", "confirm", "sealed", "synthetic"]
    start: date
    end: date
    data_version: str
    gates_version: int
    costs_version: int
    runs: dict[str, RunResult]
    gates: list[GateResult]
    trial_count: int
    equity: list[tuple[date, float, float]]  # 날짜, 전략, 비교 기준 (1에서 시작)

    def numbers(self) -> dict[str, float]:
        """보고서가 인용할 수 있는 숫자와 그 ID. LLM은 ID만 쓰고 값은 코드가 채운다."""
        out: dict[str, float] = {}
        for label, run in self.runs.items():
            if label.startswith("neighbor_"):
                continue
            pre = f"{self.segment}.{label}"
            for who, metrics in (("strategy", run.strategy), ("benchmark", run.benchmark)):
                for key, value in metrics.model_dump().items():
                    if value is not None:
                        out[f"{pre}.{who}.{key}"] = value
            for key in ("excess_cagr", "trades", "years_with_trades", "turnover_per_year", "average_positions",
                        "cost_paid", "skipped_halted", "skipped_limit", "delisted_exits"):
                out[f"{pre}.{key}"] = float(getattr(run, key))
            if label == "base":
                for year, (mine, bench) in run.yearly.items():
                    out[f"{pre}.year.{year}.strategy"] = mine
                    out[f"{pre}.year.{year}.benchmark"] = bench
        for gate in self.gates:
            if gate.value is not None:
                out[f"{self.segment}.gate.{gate.gate}"] = gate.value
        out[f"{self.segment}.trial_count"] = float(self.trial_count)
        return out


# ---------------------------------------------------------------- 판결 보고서


class Rebuttal(Model):
    rebuttal_id: str
    stage: Literal["blind", "informed"]
    weakness: str
    claim: str
    predicted_symptom: str
    check: str | None = None      # 확인에 쓴 검사 이름
    status: Literal["refuted", "confirmed", "open"]
    finding: str = ""


class Versions(Model):
    code: str
    prompts: dict[str, str]
    model: str
    data: str
    gates: int
    segments: int
    costs: int


class VerdictReport(Model):
    report_version: Literal["1"] = "1"
    report_id: str
    draft: bool                    # 봉인 구간을 열기 전이면 True
    verdict: Literal["pass", "hold", "reject"]
    headline: str
    reasons: list[str]
    strongest_rebuttal: str
    flip_conditions: list[str]
    spec: StrategySpec
    result_ids: list[str]
    gates: list[GateResult]
    rebuttals: list[Rebuttal]
    trial_count: int
    cited_numbers: dict[str, float]
    data_note: str = "2020년 이후 자료로만 검증"
    versions: Versions


CONTRACTS = {"strategy-spec": StrategySpec, "backtest-result": BacktestResult, "verdict-report": VerdictReport}


def render_schemas() -> dict[str, str]:
    out = {}
    for name, model in CONTRACTS.items():
        schema = {"$schema": "https://json-schema.org/draft/2020-12/schema", "$id": f"urn:arbiter:{name}.v1.json"}
        schema |= model.model_json_schema(mode="serialization" if name != "strategy-spec" else "validation")
        out[name] = json.dumps(schema, ensure_ascii=False, indent=2) + "\n"
    return out


if __name__ == "__main__":
    from arbiter.settings import REPO

    for name, text in render_schemas().items():
        (REPO / "contracts" / "schemas" / f"{name}.v1.json").write_text(text, encoding="utf-8", newline="\n")
        print("wrote", name)
