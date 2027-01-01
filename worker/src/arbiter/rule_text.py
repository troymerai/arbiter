"""규칙을 우리말 문장으로 풀어 쓴다. 보고서와 제출 확인 화면이 같은 글을 쓴다."""

from __future__ import annotations

import re

from arbiter.contracts import Condition, EventRule, Factor, RankRule, StrategySpec, Universe

FACTOR = {
    "close": "종가", "sma": "{n}일 이동평균", "highest_close": "직전 {n}일의 가장 높은 종가",
    "lowest_close": "직전 {n}일의 가장 낮은 종가", "return": "최근 {n}일 수익률", "volatility": "최근 {n}일 변동성",
    "volume_ratio": "직전 {n}일 평균에 견준 오늘 거래량(배)", "trading_value": "최근 {n}일 평균 거래대금",
    "flow_osc": "{n}일 거래대금 강도 오실레이터(지수평균은 12일, 26일, 10일)",
    "fear_greed": "지난 {n}일과 견준 공포와 과열 점수(0이 공포, 100이 과열)",
    "breadth": "{n}일 시장 내부 강도 점수(0에서 100)", "breadth_low": "직전 {n}일의 시장 내부 강도 가운데 가장 낮은 점수",
    "book_to_price": "자본을 시가총액으로 나눈 값(PBR의 역수)",
    "earnings_yield": "최근 1년 순이익을 시가총액으로 나눈 값(PER의 역수)",
    "roe": "최근 1년 순이익을 자본으로 나눈 값(ROE)", "profitability": "최근 1년 영업이익을 자산으로 나눈 값",
    "earnings_growth": "최근 분기 영업이익이 1년 전보다 늘어난 금액을 자산으로 나눈 값",
    "foreign_buying": "외국인이 최근 {n}일 동안 순매수한 금액을 시가총액으로 나눈 값",
    "institution_buying": "기관이 최근 {n}일 동안 순매수한 금액을 시가총액으로 나눈 값",
    "both_buying": "외국인과 기관이 최근 {n}일 동안 순매수한 금액을 시가총액으로 나눈 값",
    "foreign_days": "최근 {n}일 가운데 외국인이 순매수한 날의 수",
    "institution_days": "최근 {n}일 가운데 기관이 순매수한 날의 수",
    "supply_osc": "외국인과 기관의 {n}일 수급 오실레이터(지수평균은 12일, 26일, 9일)",
    "supply_level": "지난 {n}일과 견준 수급 오실레이터의 위치(0이 가장 비었고 100이 가장 찼다)",
    "sector_strength": "업종의 최근 {n}일 수익률 순위(0에서 100, 100이 가장 강한 업종)",
}
UNIVERSE = {"kr_stock_top_cap": "코스피와 코스닥 보통주 가운데 시가총액이 큰 {n}종목",
            "kr_etf": "국내에 상장된 ETF 가운데 시가총액이 큰 {n}종목(레버리지와 인버스는 뺀다)",
            "kr_sector_etf": "국내 업종 ETF. 업종마다 시가총액이 가장 큰 하나씩, {n}개까지"}
OP = {">": ("보다 크다", "보다 크면"), ">=": ("보다 크거나 같다", "보다 크거나 같으면"),
      "<": ("보다 작다", "보다 작으면"), "<=": ("보다 작거나 같다", "보다 작거나 같으면")}


INNER = re.compile(rf"\s*\((?:{'|'.join(FACTOR)})\)")


def outside(text: str) -> str:
    """모델이 쓴 글에서 코드 안에서만 쓰는 이름을 뺀다. "거래대금 강도(flow_osc)는"을 "거래대금 강도는"으로."""
    return INNER.sub("", text).replace("_", " ").strip()


def _has_end(word: str) -> int:
    """마지막 글자의 받침 번호. 한글과 숫자가 아니면 받침이 없는 것으로 친다."""
    last = word.rstrip(")").split("(")[0][-1]
    if last in "013678":  # 영, 일, 삼, 육, 칠, 팔
        return 1
    return (ord(last) - 0xAC00) % 28 if "가" <= last <= "힣" else 0


def josa(word: str, closed: str, open_: str) -> str:
    return word + (closed if _has_end(word) else open_)


def factor(f: Factor) -> str:
    if f.kind == "return" and f.skip:
        return f"{f.skip}일 전까지의 {f.n}일 수익률"
    return FACTOR[f.kind].format(n=f.n)


def _number(f: Factor, value: float) -> str:
    if f.kind in ("return", "volatility", "earnings_yield", "roe", "profitability", "earnings_growth",
                  "foreign_buying", "institution_buying", "both_buying"):
        return f"{value * 100:g}%"
    if f.kind == "volume_ratio":
        return f"{value:g}배"
    if f.kind in ("fear_greed", "breadth", "breadth_low", "supply_level", "sector_strength"):
        return f"{value:g}점"
    if f.kind in ("foreign_days", "institution_days"):
        return f"{value:g}일"
    return f"{value:,.0f}원" if f.kind in ("trading_value", "close", "sma") else f"{value:g}"


def condition(c: Condition, when: bool = False) -> str:
    """when이면 "-면"으로 끝낸다."""
    left = josa(factor(c.left), "이", "가")
    right = factor(c.right) if isinstance(c.right, Factor) else _number(c.left, c.right)
    if c.op == "cross_above":
        return f"{left} {josa(right, '을', '를')} 아래에서 위로 {'넘어서면' if when else '넘어선다'}"
    if c.op == "cross_below":
        return f"{left} {josa(right, '을', '를')} 위에서 아래로 {'내려가면' if when else '내려간다'}"
    return f"{left} {right}{OP[c.op][when]}"


def universe(u: Universe) -> str:
    return UNIVERSE[u.kind].format(n=u.count) + ". 매년 첫 거래일에 다시 고른다"


def _all(items: list[Condition]) -> str:
    return " 그리고 ".join(condition(c) for c in items)


def describe(spec: StrategySpec) -> list[str]:
    """규칙 한 벌을 "대상: …"처럼 짧은 줄로 적는다."""
    rule, out = spec.rule, [f"대상: {universe(spec.universe)}"]
    if isinstance(rule, RankRule):
        when = {"weekly": "매주 마지막 거래일", "monthly": "매달 마지막 거래일"}[rule.rebalance]
        order = "큰" if rule.order == "high" else "작은"
        out.append(f"고르기: {josa(factor(rule.by), '이', '가')} {order} 순서로 {rule.top_n}종목")
        if rule.filters:
            out.append(f"거르기: {_all(rule.filters)}")
        out.append(f"갈아타기: {when}의 종가로 다시 골라 같은 금액씩 담는다")
    if isinstance(rule, EventRule):
        out.append(f"사는 조건: {_all(rule.entry)}")
        ways = [f"산 지 {rule.hold_days}거래일이 지나면 판다"] if rule.hold_days else []
        if rule.exit:  # 여럿이면 모두 맞을 때만 판다
            ways.append(" 그리고 ".join([*map(condition, rule.exit[:-1]), condition(rule.exit[-1], True)]) + " 판다")
        ways += [f"산 값보다 {rule.stop_loss * 100:g}% 내리면 판다"] if rule.stop_loss else []
        ways += [f"산 값보다 {rule.take_profit * 100:g}% 오르면 판다"] if rule.take_profit else []
        out.append("파는 조건: " + ". ".join(ways))
        out.append(f"보유: 한 번에 {rule.max_positions}종목까지 같은 금액씩. 자리가 모자라면 "
                   f"{josa(factor(rule.priority), '이', '가')} 큰 종목부터 산다")
    return [*out, "체결: 신호가 난 다음 거래일의 시가"]
