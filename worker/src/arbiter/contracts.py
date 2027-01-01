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
# 공시에 적힌 재무 값으로 계산하는 것. 보고서가 나온 다음 거래일부터 쓴다
FUNDAMENTAL = frozenset({"book_to_price", "earnings_yield", "roe", "profitability", "earnings_growth"})
# 외국인과 기관이 사고판 금액으로 계산하는 것. 장이 끝난 뒤에 나오므로 다음 거래일 시가부터 쓴다
INVESTOR = frozenset({"foreign_buying", "institution_buying", "both_buying", "foreign_days", "institution_days",
                      "supply_osc", "supply_level"})
STOCK_ONLY = FUNDAMENTAL | INVESTOR | {"sector_strength"}  # ETF에는 없는 값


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
        "flow_osc",         # 거래대금 강도: 사고파는 힘의 n일 합이 평소보다 세지는지. 0보다 크면 세지는 중
        # 아래 셋은 시장 전체의 값이라 모든 종목에 똑같다
        "fear_greed",       # 공포와 과열: 코스피의 이격과 RSI가 지난 n일 가운데 몇 번째인지 (0~100)
        "breadth",          # 시장 내부 강도: 오른 종목 쪽 쏠림의 n일 평균이 지난 252일 가운데 몇 번째인지 (0~100)
        "breadth_low",      # 오늘을 뺀 직전 n일의 시장 내부 강도(5일 평균) 가운데 가장 낮은 값
        # 아래 다섯은 그날까지 나온 가장 최근 보고서의 값으로 계산한다. n이 없다
        "book_to_price",    # 자본 / 시가총액 (PBR의 역수)
        "earnings_yield",   # 최근 1년 순이익 / 시가총액 (PER의 역수)
        "roe",              # 최근 1년 순이익 / 자본
        "profitability",    # 최근 1년 영업이익 / 자산
        "earnings_growth",  # (최근 분기 영업이익 - 1년 전 같은 분기 영업이익) / 자산
        # 외국인과 기관의 수급
        "foreign_buying",   # 외국인이 n일 동안 순매수한 금액 / 시가총액
        "institution_buying",  # 기관이 n일 동안 순매수한 금액 / 시가총액
        "both_buying",      # 외국인과 기관을 더한 것
        "foreign_days",     # 최근 n일 가운데 외국인이 순매수한 날의 수. n과 같으면 n일 연속 순매수다
        "institution_days",  # 최근 n일 가운데 기관이 순매수한 날의 수
        "supply_osc",       # 수급 오실레이터: both_buying(n)의 흐름이 평소보다 세지는지. 0보다 크면 세지는 중
        "supply_level",     # 수급 오실레이터(5일)가 지난 n일 가운데 몇 번째인지 (0~100). 0에 가까우면 수급 빈집
        "sector_strength",  # 종목이 든 업종의 n일 평균 수익률이 업종들 가운데 몇 번째인지 (0~100). 100이면 가장 강하다
    ]
    n: Lookback | None = None
    skip: Annotated[int, Field(ge=0, le=60)] = 0

    @model_validator(mode="after")
    def _shape(self) -> Factor:
        if (self.kind == "close" or self.kind in FUNDAMENTAL) != (self.n is None):
            raise ValueError(f"{self.kind}: n은 종가와 재무 값에는 없고 나머지에는 있어야 합니다")
        if self.skip and self.kind != "return":
            raise ValueError("skip은 return에만 씁니다")
        return self


class Condition(Model):
    left: Factor
    op: Literal[">", ">=", "<", "<=", "cross_above", "cross_below"]
    right: Factor | float


class Universe(Model):
    kind: Literal["kr_stock_top_cap", "kr_etf", "kr_sector_etf"] = "kr_stock_top_cap"
    count: Annotated[int, Field(ge=1, le=500)] = 300
    reconstitution: Literal["yearly_first_trading_day"] = "yearly_first_trading_day"


class EventRule(Model):
    """조건을 만족한 날 들어가고, 정한 날수나 조건으로 나온다."""

    type: Literal["event"] = "event"
    entry: Annotated[list[Condition], Field(min_length=1, max_length=5)]
    hold_days: Annotated[int, Field(ge=1, le=250)] | None = None
    exit: Annotated[list[Condition], Field(max_length=3)] = []  # 여럿이면 모두 맞을 때 판다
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


def factors_in(rule: EventRule | RankRule) -> set[str]:
    """규칙에 쓰인 값의 종류."""
    used = [c for name in ("entry", "exit", "filters") for c in getattr(rule, name, [])]
    sides = [x for c in used for x in (c.left, c.right) if isinstance(x, Factor)]
    return {f.kind for f in [*sides, rule.priority if isinstance(rule, EventRule) else rule.by]}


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

    def factors(self) -> set[str]:
        return factors_in(self.rule)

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
    segment: Literal["dev", "confirm", "sealed", "review", "synthetic"]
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


# ---------------------------------------------------------------- 보고서 화면


class PageRow(Model):
    """화면의 한 줄. 숫자는 이미 글자로 바꿔 두었다. 웹은 다시 계산하거나 반올림하지 않는다."""

    title: str
    state: Literal["good", "warn", "bad", "none"]
    mark: str
    text: str = ""
    note: str = ""


class ReportPage(Model):
    """보고서 화면에 보이는 글자 그대로. 작업 서버가 만들고 웹은 그리기만 한다."""

    page_version: Literal["1"] = "1"
    report_id: str
    name: str
    verdict: Literal["pass", "hold", "reject"]
    verdict_text: str
    draft: bool
    headline: str
    facts: list[str]
    reasons: list[str]
    metrics: list[tuple[str, str, str]]     # 지표, 전략, 비교 기준
    years: list[tuple[str, str, str, str]]  # 연도, 전략, 비교 기준, 차이
    gates: list[PageRow]
    strongest_rebuttal: str
    rebuttals: list[PageRow]
    checks: list[PageRow]
    flip_intro: str
    flip_conditions: list[str]
    original_text: str
    rule: list[str]
    interpretations: list[str]
    cautions: list[str]
    sources: str
    equity: list[tuple[date, float, float]]


class Holding(Model):
    code: str
    name: str
    weight: str


class TrackPage(Model):
    """판결 뒤에도 규칙대로 굴려 본 전략 하나. 낸 사람과, 공개된 전략이면 따라가는 사람이 본다."""

    page_version: Literal["1"] = "1"
    kind: Literal["live", "replay"]
    note: str
    name: str
    verdict: Literal["pass", "hold", "reject"]
    verdict_text: str
    started: date
    as_of: date
    columns: list[str]
    metrics: list[list[str]]
    months: list[list[str]]
    equity: list[tuple[date, float, float]]
    drawdown: list[tuple[date, float, float]]
    holdings: list[Holding]
    signal_text: str       # 확정 신호인지 임시 신호인지
    joining: list[str]
    leaving: list[str]
    next_review: date


class TrackRow(Model):
    strategy_id: int
    name: str
    verdict: Literal["pass", "hold", "reject"]
    verdict_text: str
    text: str


class PortfolioPage(Model):
    """통과한 전략을 합친 모의 포트폴리오. 회원이면 누구나 본다. 회원이 낸 전략의 이름은 넣지 않는다."""

    page_version: Literal["1"] = "1"
    kind: Literal["live", "replay"]
    note: str
    started: date
    as_of: date
    holdings: list[PageRow]
    changes: list[str]
    columns: list[str]
    metrics: list[list[str]]
    years: list[list[str]]
    months: list[list[str]]
    equity: list[tuple[date, float, float]]
    drawdown: list[tuple[date, float, float]]
    parts: list[list[str]]         # 이름, 비중, 더해 준 수익, 출렁임에서 차지한 몫
    correlations: list[list[str]]  # 첫 줄은 이름
    tracked: list[TrackRow]        # 통과하지 못했지만 계속 지켜보는 공개 전략
    next_review: date
    rules: list[str]
    cautions: list[str]
    sources: str


class Mark(Model):
    """점수 하나. score는 0~100이고 막대의 길이로 쓴다."""

    title: str
    score: int
    text: str


class SectorTable(Model):
    market: str
    rows: list[list[str]]          # 업종, 1일, 1주, 1개월, 6개월, 6개월 순위


class HeatMap(Model):
    """업종 히트맵. 네모의 크기는 시가총액, 색은 등락률이다. 종목은 시가총액이 큰 차례다."""

    market: str
    sectors: dict[str, list[list[str]]]   # 업종마다 종목, 시가총액, 1일, 1주, 1개월, 6개월


class Gauge(Model):
    """한국 시장과 날짜가 다른 지표 하나. 기준일을 저마다 적는다."""

    title: str
    text: str                      # 무엇을 재는 값인지
    as_of: date
    value: str
    change: str                    # 바로 앞 값과의 차이
    before: list[list[str]]        # 1주 전, 1개월 전, 1년 전
    line: list[tuple[date, float]]


class StateRow(Model):
    strategy_id: int
    name: str
    verdict: Literal["pass", "hold", "reject"]
    cells: list[str]               # states와 같은 차례의 연 초과수익


class MarketPage(Model):
    """시장 상태 화면. 시장을 보여 주기만 하고, 여기 있는 2026년 값은 전략 검증에 들어가지 않는다."""

    page_version: Literal["1"] = "1"
    as_of: date
    changes: list[str]             # 전 거래일과 달라진 점
    state: str                     # 지금 국면
    state_since: date
    state_days: int
    state_reasons: list[str]
    state_rule: str
    trend: list[tuple[date, float, float]]   # 코스피, 200일 평균
    mood: Mark                     # 공포·탐욕 지수. 이름, 점수, 구간
    mood_before: list[Mark]        # 1주 전, 1개월 전, 1년 전
    mood_items: list[Mark]
    mood_method: str
    mood_line: list[tuple[date, float, float]]  # 점수, 20일 평균
    indexes: list[list[str]]       # 지수, 종가, 1일, 1주, 1개월, 올해
    breadth: list[list[str]]       # 시장, 상승, 보합, 하락, 신고가, 신저가, 200일 평균 위
    breadth_text: str
    sectors: list[SectorTable]
    heat: list[HeatMap] | None = None     # 히트맵이 생기기 전에 만든 화면에는 없다
    abroad: list[Gauge] = []              # 저장해도 되는 미국 지표. VIX는 웹이 바로 읽어 보여 주고 저장하지 않는다
    etfs: list[list[str]]          # 종목코드, 분류, 이름, 1일, 1주, 1개월
    etf_ranks: list[PageRow]       # title은 순위의 이름, mark는 값, text는 ETF 이름
    states: list[str]              # 국면 이름. 첫 칸이 지금 국면
    state_counts: list[int]
    strategies: list[StateRow]
    strategies_period: str


class MarketFlows(Model):
    """시장 상태 화면에 얹는 수급. 한국투자증권 약관 때문에 따로 두고, 밖에 공개하기 전에 이것만 가린다."""

    page_version: Literal["1"] = "1"
    as_of: date
    changes: list[str]
    indexes: dict[str, list[list[str]]]      # 지수마다 기간, 외국인, 기관, 개인
    trends: dict[str, str]                   # 지수마다 외국인과 기관 수급의 흐름
    trend_note: str
    sectors: dict[str, dict[str, list[str]]]  # 시장, 업종마다 외국인, 기관, 개인의 1주 합과 흐름
    etfs: dict[str, list[str]]               # 종목코드마다 외국인, 기관, 개인의 1주 합
    etf_ranks: list[PageRow]


class Proposal(Model):
    """말로 적은 전략을 규칙으로 옮긴 것. 낸 사람이 화면에서 확인한 뒤에야 검증한다."""

    proposal_version: Literal["1"] = "1"
    name: str
    spec: StrategySpec | None   # 옮기지 못했으면 None. tuned_on_past_results는 회원이 답할 때 바뀐다
    rule_hash: str | None
    rule: list[str]             # 우리말로 푼 규칙
    interpretations: list[str]
    questions: list[str]
    unsupported: list[str]
    family_text: str
    trials: int                 # 같은 계열을 지금까지 시험한 횟수


CONTRACTS = {"strategy-spec": StrategySpec, "backtest-result": BacktestResult, "verdict-report": VerdictReport,
             "report-page": ReportPage, "proposal": Proposal, "track-page": TrackPage, "portfolio-page": PortfolioPage,
             "market-page": MarketPage, "market-flows": MarketFlows}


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
