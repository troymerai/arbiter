"""비슷한 규칙을 같은 계열로 묶는다. 낸 사람이 적은 계열 이름은 믿지 않는다.

이름만 바꾸거나 숫자를 조금 바꿔 다시 내면 시도 횟수를 숨길 수 있다. 그래서 신호의 뼈대(어떤 값을 어느 쪽으로 보나)만 보고
코드가 계열을 정한다. 덧붙인 조건, 손절, 종목 수, 기간의 길이가 달라도 뼈대가 같으면 같은 계열이다.
"""

from __future__ import annotations

from arbiter.contracts import Condition, EventRule, Factor, StrategySpec

FAMILY_KO = {
    "momentum": "모멘텀(오른 것을 산다)", "short_term_reversal": "단기 반전(최근에 내린 것을 산다)",
    "long_term_reversal": "장기 반전(오래 내린 것을 산다)", "low_volatility": "저변동성", "high_volatility": "고변동성",
    "volume_signal": "거래량 신호", "trading_value_signal": "거래대금 신호", "price_level": "주가 수준",
    "new_high_breakout": "신고가 돌파", "new_low_reversal": "신저가 반전", "ma_trend": "이동평균 추세",
    "ma_reversal": "이동평균 반전", "flow_strength": "거래대금 강도", "market_breadth": "시장 내부 강도",
    "market_mood": "시장의 공포와 과열", "value": "가치(값이 싼 것을 산다)", "growth_price": "비싼 것을 산다",
    "profitability": "수익성", "earnings_growth": "이익 성장", "investor_buying": "외국인과 기관을 따라 산다",
    "investor_selling": "외국인과 기관이 판 것을 산다", "sector_momentum": "강한 업종", "sector_reversal": "약한 업종",
}
MAIN_FIRST = ("supply_level", "supply_osc", "both_buying", "foreign_buying", "institution_buying", "foreign_days",
              "institution_days", "book_to_price", "earnings_yield", "profitability", "roe", "earnings_growth", "flow_osc",
              "breadth", "breadth_low", "sector_strength", "highest_close", "lowest_close", "sma", "return", "volatility",
              "volume_ratio", "trading_value", "fear_greed", "close")
UP = {">", ">=", "cross_above"}
LONG = 60  # 이보다 긴 기간의 하락을 사면 장기 반전으로 본다


def _signal(kind: str, up: bool, n: int) -> str:
    match kind:
        case "return":
            return "momentum" if up else "short_term_reversal" if n <= LONG else "long_term_reversal"
        case "volatility":
            return "high_volatility" if up else "low_volatility"
        case "volume_ratio":
            return "volume_signal"
        case "trading_value":
            return "trading_value_signal"
        case "highest_close":
            return "new_high_breakout" if up else "ma_reversal"
        case "lowest_close":
            return "new_low_reversal" if not up else "ma_trend"
        case "book_to_price" | "earnings_yield":
            return "value" if up else "growth_price"
        case "roe" | "profitability":
            return "profitability"
        case "earnings_growth":
            return "earnings_growth"
        case "supply_level" | "supply_osc" | "both_buying" | "foreign_buying" | "institution_buying" | "foreign_days" \
                | "institution_days":
            return "investor_buying" if up else "investor_selling"
        case "sector_strength":
            return "sector_momentum" if up else "sector_reversal"
        case "flow_osc":
            return "flow_strength"
        case "breadth" | "breadth_low":
            return "market_breadth"
        case "fear_greed":
            return "market_mood"
        case "sma":
            return "ma_trend" if up else "ma_reversal"
    return "price_level"


def _reach(c: Condition) -> tuple[Factor, bool, int]:
    """조건에서 신호를 정하는 값, 방향, 기간. 이동평균끼리는 짧은 쪽이 위로 가면 상승이다."""
    up, right = c.op in UP, c.right if isinstance(c.right, Factor) else None
    if right is None:
        return c.left, up, c.left.n or 0
    left_rank, right_rank = MAIN_FIRST.index(c.left.kind), MAIN_FIRST.index(right.kind)
    if c.left.kind == right.kind:  # 짧은 기간의 값이 긴 기간의 값보다 크면 오르는 쪽이다
        return right, up == ((c.left.n or 0) <= (right.n or 0)), max(c.left.n or 0, right.n or 0)
    return (right, up, right.n or 0) if right_rank < left_rank else (c.left, not up, c.left.n or 0)


def family_of(spec: StrategySpec) -> str:
    rule = spec.rule
    if isinstance(rule, EventRule):
        main, up, n = min((_reach(c) for c in rule.entry), key=lambda x: MAIN_FIRST.index(x[0].kind))
        return _signal(main.kind, up, n)
    return _signal(rule.by.kind, rule.order == "high", rule.by.n or 0)


def with_family(spec: StrategySpec) -> StrategySpec:
    return spec.model_copy(update={"family": family_of(spec)})
