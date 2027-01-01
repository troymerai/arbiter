"""에이전트가 새로 내거나 옮겨 적는 매매 규칙의 형식. 판결에는 쓰이지 않는다."""

from __future__ import annotations

from operator import ge, gt, le, lt
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, Field, model_validator

from arbiter.contracts import FUNDAMENTAL, STOCK_ONLY, Condition, EventRule, RankRule, Universe, factors_in

Rule = Annotated[EventRule | RankRule, Field(discriminator="type")]  # 틀렸을 때 고른 모양의 잘못만 알려 준다

MIRROR = {">": "<", "<": ">", ">=": "<=", "<=": ">=", "cross_above": "cross_below", "cross_below": "cross_above"}
ALWAYS_PLUS = {"close", "sma", "highest_close", "lowest_close", "volatility", "volume_ratio", "trading_value"}
HOLDS = {">": gt, "<": lt, ">=": ge, "<=": le, "cross_above": gt, "cross_below": lt}
SCORES = {"fear_greed", "breadth", "breadth_low", "supply_level", "sector_strength"}  # 0에서 100 사이의 점수


def _drop_unused(value):
    """뜻이 달라지지 않는 것만 고친다. 그 지표가 쓰지 않는 칸은 비우고, 종가는 왼쪽에 두고, 손절과 익절의 부호를 맞춘다."""
    if isinstance(value, list):
        return [_drop_unused(v) for v in value]
    if not isinstance(value, dict):
        return value
    out = {k: _drop_unused(v) for k, v in value.items()}
    if out.get("kind") == "close" or out.get("kind") in FUNDAMENTAL:
        out.pop("n", None)
    if "kind" in out and out["kind"] != "return":
        out.pop("skip", None)
    left, right = out.get("left"), out.get("right")
    if (isinstance(left, dict) and isinstance(right, dict) and right.get("kind") == "close" != left.get("kind")
            and out.get("op") in MIRROR):  # "최저가가 종가보다 크다"와 "종가가 최저가보다 작다"는 같은 규칙이다
        out |= {"left": right, "op": MIRROR[out["op"]], "right": left}
    for name in ("stop_loss", "take_profit"):  # "5% 손절"을 -0.05로 적기도 한다
        if isinstance(out.get(name), int | float):
            out[name] = abs(out[name]) or None
    return out


def _decides_nothing(c: Condition) -> str:
    """늘 맞거나 한 번도 맞을 수 없는 조건이면 그 까닭을 적는다."""
    kind, x = c.left.kind, c.right
    if not isinstance(x, int | float):
        return ""
    if kind in ALWAYS_PLUS and x <= 0:
        hint = ". 거래대금 강도를 뜻했다면 flow_osc를 쓰세요" if kind == "trading_value" else ""
        return f"{kind}는 늘 0보다 큰 값이라 {c.op} {x:g}로는 고르는 것이 없습니다{hint}"
    if kind in SCORES and 0 < x < 1:
        return f"{kind}는 0에서 100 사이의 점수입니다. 70%는 0.7이 아니라 70으로 적으세요"
    low, high = (0, 100) if kind in SCORES else (0, c.left.n) if kind.endswith("_days") else (None, None)
    if low is None:
        return ""
    at_low, at_high = (HOLDS[c.op](v, x) for v in (low, high))
    if at_low == at_high:  # 양쪽 끝에서 답이 같으면 그 사이에서도 같다
        return f"{kind}는 {low}에서 {high} 사이라서 {c.op} {x:g}는 {'늘 맞습니다' if at_low else '한 번도 맞을 수 없습니다'}"
    return ""


def _check_conditions(rule: EventRule | RankRule) -> None:
    for name in ("entry", "exit", "filters"):
        for c in getattr(rule, name, []):
            if why := _decides_nothing(c):
                raise ValueError(why)


class Idea(BaseModel):
    """탐색 에이전트가 낸 규칙 하나."""

    name: Annotated[str, Field(min_length=1, max_length=60)]
    reason: Annotated[str, Field(min_length=10, max_length=600)]
    universe: Universe
    rule: Annotated[Rule, BeforeValidator(_drop_unused)]

    @model_validator(mode="after")
    def _makes_sense(self) -> Idea:
        """돌려도 뜻이 없는 규칙은 돌리기 전에 돌려보낸다."""
        same_for_all = {"fear_greed", "breadth", "breadth_low"}
        if isinstance(self.rule, RankRule) and self.rule.by.kind in same_for_all:
            raise ValueError("시장 전체의 값으로는 종목을 줄 세울 수 없습니다")
        if self.universe.kind != "kr_stock_top_cap" and factors_in(self.rule) & STOCK_ONLY:
            raise ValueError("ETF에는 재무 값, 수급, 업종 순위가 없습니다")
        _check_conditions(self.rule)
        return self


class Interpretation(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=60)]
    universe: Universe = Universe()
    rule: Annotated[Rule | None, BeforeValidator(_drop_unused)]
    interpretations: Annotated[list[Annotated[str, Field(max_length=300)]], Field(max_length=6)] = []
    questions: Annotated[list[Annotated[str, Field(max_length=200)]], Field(max_length=3)] = []
    unsupported: Annotated[list[Annotated[str, Field(max_length=200)]], Field(max_length=5)] = []

    @model_validator(mode="after")
    def _no_rule_when_unsupported(self) -> Interpretation:
        """못 옮기는 조건이 하나라도 있으면 규칙을 내지 않는다. 빠진 조건을 모르고 검증하는 일을 막는다."""
        if self.unsupported:
            self.rule = None
        if self.rule:
            _check_conditions(self.rule)
        return self
