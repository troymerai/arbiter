"""에이전트가 내놓는 것의 형식."""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, BeforeValidator, Field, model_validator

from arbiter.contracts import EventRule, RankRule


class Weakness(StrEnum):
    look_ahead = "look_ahead"
    survivorship = "survivorship"
    selection = "selection"
    full_sample_scaling = "full_sample_scaling"
    overlapping_samples = "overlapping_samples"
    unrealistic_fill = "unrealistic_fill"
    single_regime = "single_regime"
    post_hoc_rule = "post_hoc_rule"
    unadjusted_price = "unadjusted_price"
    halt_or_limit_fill = "halt_or_limit_fill"
    concentration = "concentration"
    capacity = "capacity"
    weak_rationale = "weak_rationale"


WEAKNESS_KO = {
    "look_ahead": "그때는 알 수 없던 정보를 신호에 썼다",
    "survivorship": "지금 남아 있는 종목만으로 과거를 검증했다",
    "selection": "여러 번 돌려 보고 가장 좋은 것을 골랐는데 그 횟수를 밝히거나 보정하지 않았다",
    "full_sample_scaling": "전체 기간의 평균이나 최댓값으로 과거 값을 정규화했다",
    "overlapping_samples": "기간이 겹치는 수익률을 서로 다른 표본처럼 세었다",
    "unrealistic_fill": "신호가 나온 가격에 바로 체결했거나 비용을 빼지 않았다",
    "single_regime": "한 장세의 성과만으로 결론을 냈다",
    "post_hoc_rule": "결과를 본 뒤 손절이나 예외 규칙을 덧붙였다",
    "unadjusted_price": "분할이나 합병을 고치지 않은 주가를 썼다",
    "halt_or_limit_fill": "거래정지나 상한가 종목을 살 수 있다고 가정했다",
    "concentration": "몇 종목이나 며칠에 성과가 몰릴 수 있다",
    "capacity": "거래대금에 비해 사는 금액이 클 수 있다",
    "weak_rationale": "왜 통하는지 설명이 약해 우연일 수 있다",
}
# 에이전트가 확인할 검사를 적지 않았을 때 쓰는 검사
DEFAULT_CHECK = {"single_regime": "regime_split", "concentration": "top_names_removed", "capacity": "capacity",
                 "weak_rationale": "random_pick", "selection": "random_pick", "survivorship": "delisting_zero",
                 "unrealistic_fill": "execution_delay"}
DEFECTS = list(WEAKNESS_KO)[:10]  # 품질 검사에서 쓰는 결함 유형 10개
# ARBITER 엔진으로 돌린 결과에는 있을 수 없는 문제. 제출된 검증 방법이 따로 있을 때만 말이 된다
ENGINE_PREVENTS = {"look_ahead", "survivorship", "full_sample_scaling", "overlapping_samples", "unrealistic_fill",
                   "unadjusted_price", "halt_or_limit_fill"}

LONGEST = 700


def finish_sentence(text: str) -> str:
    """길이 제한에 걸려 문장 중간에서 끊겼으면 마지막으로 끝난 문장까지만 남긴다."""
    if len(text) < LONGEST - 5 or text.rstrip().endswith((".", "!", "?")):
        return text
    end = max(text.rfind(f"{mark} ") for mark in ".!?")
    return text[: end + 1] if end > 0 else text


Text = Annotated[str, Field(min_length=1, max_length=LONGEST), AfterValidator(finish_sentence)]


class CheckChoice(BaseModel):
    check: str
    why: Text


class Design(BaseModel):
    choices: Annotated[list[CheckChoice], Field(min_length=1, max_length=5)]


class Defect(BaseModel):
    weakness: Weakness
    evidence: Text


class Concern(BaseModel):
    weakness: Weakness
    claim: Text
    predicted_symptom: Text
    check: str | None = None


class BlindRebuttal(BaseModel):
    defects: Annotated[list[Defect], Field(max_length=4)] = []
    concerns: Annotated[list[Concern], Field(max_length=3)] = []

    @model_validator(mode="after")
    def _only_plain_mistakes(self) -> BlindRebuttal:
        """쏠림, 금액, 약한 근거는 잘못이 아니라 확인할 거리다. defects에 적었으면 concerns로 옮긴다."""
        soft = [Concern(weakness=d.weakness, claim=d.evidence, predicted_symptom="짝지은 검사에서 의심스러운 값이 나온다.")
                for d in self.defects if d.weakness not in DEFECTS]
        self.defects = [d for d in self.defects if d.weakness in DEFECTS]
        self.concerns = [*self.concerns, *soft]
        return self


class NewDoubt(Concern):
    """엔진이 낸 결과를 보고 새로 품은 의심. 엔진이 막는 문제는 고를 수 없다."""

    weakness: Literal["selection", "single_regime", "post_hoc_rule", "concentration", "capacity", "weak_rationale"]


class Finding(BaseModel):
    rebuttal_id: str
    status: Literal["refuted", "confirmed", "open"]
    finding: Text


class InformedRebuttal(BaseModel):
    findings: list[Finding] = []
    new_rebuttals: Annotated[list[NewDoubt], Field(max_length=2)] = []
    request_checks: Annotated[list[str], Field(max_length=3)] = []


class VerdictText(BaseModel):
    headline: Annotated[str, Field(min_length=1, max_length=200)]
    reasons: Annotated[list[Text], Field(min_length=1, max_length=5)]
    strongest_rebuttal: Text
    flip_conditions: Annotated[list[Text], Field(min_length=1, max_length=4)]


def _drop_unused(value):
    """그 지표가 쓰지 않는 칸을 비운다. 모델은 빈칸도 채우려고 하는데, 뜻이 달라지지는 않는다."""
    if isinstance(value, list):
        return [_drop_unused(v) for v in value]
    if not isinstance(value, dict):
        return value
    out = {k: _drop_unused(v) for k, v in value.items()}
    if out.get("kind") == "close":
        out.pop("n", None)
    if "kind" in out and out["kind"] != "return":
        out.pop("skip", None)
    return out


class Interpretation(BaseModel):
    name: str
    rule: Annotated[EventRule | RankRule | None, BeforeValidator(_drop_unused)]
    interpretations: list[str] = []
    questions: list[str] = []
    unsupported: list[str] = []
