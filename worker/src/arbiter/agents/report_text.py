"""보고서 문장 검사와 숫자 채우기. LLM이 쓴 문장에는 값이 아니라 {{ID}}만 있어야 한다."""

from __future__ import annotations

import math
import re

ID = re.compile(r"\{\{\s*([A-Za-z0-9_.]+)\s*\}\}")
NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
FOREIGN = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u0400-\u04ff\u0600-\u06ff\u0e00-\u0e7f]")
UNIT = re.compile(r"\s*(%|퍼센트|배|번|건|종목|거래일|일|주|개|년|월|억|만|원|\d|\.\d|\})")
LATIN = re.compile(r"[A-Za-z]{2,}")
LATIN_OK = {"ETF", "KOSPI", "KOSDAQ", "ARBITER", "RSI", "PER", "PBR", "ROE", "CD"}
ADVICE = re.compile(r"매수하세요|매도하세요|사세요|파세요|사야 한다|팔아야 한다|투자하세요")
GAIN_AFTER = re.compile(r"^[^.{]{0,14}?(더 벌|앞섰|앞선|이겼|웃돌|높았)")

COUNTS = ("trades", "years_with_trades", "trial_count", "skipped_halted", "skipped_limit", "delisted_exits",
          "up_months", "down_months", "draws", "removed", "min_sample", "average_positions")
RATIOS = ("sharpe", "sortino", "beta", "turnover_per_year")
LOGS = ("first_half", "second_half", "best_year_out")  # 로그로 잰 값. 읽는 사람에게는 %로 바꿔 보인다
SHARES = ("deflated_sharpe", "param_neighbors", "beats_share", "share_over_1pct")


def format_number(key: str, value: float) -> str:
    last = key.rsplit(".", 1)[-1]
    if last in COUNTS:
        return f"{value:,.0f}"
    if last in RATIOS:
        return f"{value:.2f}"
    if last in LOGS:
        return f"{math.expm1(value) * 100:+.1f}%"
    if "excess" in last or last in ("alpha", "after_cost", "simple_version"):
        return f"{value * 100:+.1f}%p"
    if last in SHARES:
        return f"{value * 100:.1f}".removesuffix(".0") + "%"
    return f"{value * 100:.1f}%"


def allowed_numbers(*sources: str) -> set[str]:
    out = {str(y) for y in range(2020, 2027)}
    for text in sources:
        for m in NUMBER.findall(text):
            n = m.replace(",", "")
            out |= {n, n.removesuffix(".0")}  # 95.0%는 95%라고 써도 된다
    return out


def percent_only(*sources: str) -> set[str]:
    """자료에서 언제나 %를 달고 나온 숫자."""
    seen: dict[str, bool] = {}
    for text in sources:
        for m in NUMBER.finditer(text):
            for n in {m[0], m[0].removesuffix(".0")}:
                seen[n] = seen.get(n, True) and text[m.end() : m.end() + 1] == "%"
    return {n for n, always in seen.items() if always}


def with_percent(text: str, percents: set[str]) -> str:
    """모델이 "기준 95.0"처럼 %를 빼먹으면 채운다. 뒤에 다른 단위가 붙은 숫자는 건드리지 않는다."""
    return NUMBER.sub(lambda m: m[0] + "%" if m[0] in percents and not UNIT.match(text[m.end():]) else m[0], text)


NAMES = {
    "min_sample": "최소 표본", "after_cost": "비용을 뺀 성과", "deflated_sharpe": "시도 횟수 보정",
    "param_neighbors": "파라미터 이웃",
    "simple_version": "단순 버전 비교", "best_year_out": "시기 쏠림", "rebuttals_resolved": "반박 해소",
    "sealed": "봉인 구간", "tuned_rule": "규칙을 정한 때",
    "execution_delay": "하루 늦은 체결", "regime_split": "장세 나누기", "subperiods": "기간 나누기",
    "large_caps_only": "활발한 종목만", "top_names_removed": "상위 종목 빼기", "delisting_zero": "상장폐지 전액 손실",
    "capacity": "굴릴 수 있는 금액", "random_pick": "무작위 비교", "market_beta": "시장 몫 빼기",
}


def plain_names(text: str) -> str:
    """ID가 아닌 자리에 적힌 관문과 검사의 영어 이름을 우리말로 바꾼다."""
    parts = re.split(r"(\{\{.*?\}\})", text)
    for i in range(0, len(parts), 2):
        for name, korean in NAMES.items():
            parts[i] = parts[i].replace(name, korean)
    return "".join(parts)


def problems(text: str, numbers: dict[str, float], allowed: set[str]) -> list[str]:
    out = []
    for key in ID.findall(text):
        if key not in numbers:
            out.append(f"목록에 없는 ID를 썼다: {key}")
    if left := FOREIGN.findall(text):
        out.append(f"한국어가 아닌 문자가 섞였다: {''.join(dict.fromkeys(left))[:20]}")
    bare = ID.sub(" ", text)
    if words := [w for w in LATIN.findall(bare) if w not in LATIN_OK]:
        out.append(f"영어 단어가 섞였다: {', '.join(dict.fromkeys(words[:5]))}")
    if loose := [n for n in NUMBER.findall(bare) if n.replace(",", "") not in allowed]:
        out.append(f"숫자를 직접 썼다: {', '.join(loose[:5])}. ID로 바꾸거나 빼야 한다")
    if "{" in bare or "}" in bare:
        out.append("ID 표시의 괄호 모양이 틀렸다")
    if ADVICE.search(text):
        out.append("매매를 권하는 말이 있다")
    for m in ID.finditer(text):
        if numbers.get(m[1], 0) < 0 and GAIN_AFTER.match(text[m.end():]):
            out.append(f"{m[1]}은 마이너스인데 더 좋은 것처럼 썼다")
    return out


SENTENCE = re.compile(r"(?<=[.!?])\s+")


def salvage(text: str, numbers: dict[str, float], allowed: set[str], instead: str) -> str:
    """규칙을 어긴 문장만 뺀다. 남는 문장이 없으면 instead를 쓴다. 원문은 호출 기록에 그대로 있다."""
    good = [s for s in SENTENCE.split(text) if s.strip() and not problems(s, numbers, allowed)]
    return " ".join(good) or instead


RUNS = {"base": "기본 비용", "cost_x2": "비용 2배", "simple": "단순 버전"}
MEANS = {
    "cagr": "연수익률", "volatility": "연 변동성", "max_drawdown": "가장 크게 잃었을 때의 낙폭", "sharpe": "샤프 비율",
    "sortino": "소르티노 비율", "total_return": "전체 기간 수익률", "excess_cagr": "연수익률이 비교 기준보다 높은 정도",
    "trades": "매매 수", "years_with_trades": "매매가 있던 연도 수",
    "turnover_per_year": "한 해에 자산 전체를 몇 번 바꿔 담았나",
    "average_positions": "평균 보유 종목 수", "cost_paid": "전체 기간에 낸 비용의 합(자산 대비)",
    "skipped_halted": "거래정지로 못 한 주문", "skipped_limit": "상한가나 하한가로 못 한 주문",
    "delisted_exits": "상장폐지로 정리한 수",
    "gate.min_sample": "매매 수", "gate.after_cost": "비용 2배까지 넣은 연 초과 성과 가운데 낮은 쪽",
    "gate.deflated_sharpe": "시도 횟수를 반영해도 금리보다 더 번 것이 우연이 아닐 확률",
    "gate.param_neighbors": "규칙의 숫자를 조금 바꿔도 비교 기준을 이긴 비율",
    "gate.simple_version": "추가 조건을 뺀 핵심 규칙의 연 초과 성과",
    "gate.best_year_out": "가장 좋았던 해를 뺀 나머지 기간에 비교 기준보다 더 불어난 정도. 0보다 작으면 한 해에 몰린 성과",
    "trial_count": "같은 계열을 시험한 횟수",
    "execution_delay.excess_cagr": "하루 더 늦게, 곧 신호 이틀 뒤 시가에 사고팔 때의 연 초과 성과",
    "regime_split.up_months": "비교 기준이 오른 달의 수", "regime_split.down_months": "비교 기준이 내린 달의 수",
    "regime_split.up_excess": "오른 달의 월평균 초과 성과", "regime_split.down_excess": "내린 달의 월평균 초과 성과",
    "subperiods.first_half": "기간 앞 절반에 비교 기준보다 더 불어난 정도",
    "subperiods.second_half": "기간 뒤 절반에 비교 기준보다 더 불어난 정도",
    "large_caps_only.excess_cagr": "거래가 활발한 절반의 종목만 썼을 때의 연 초과 성과",
    "top_names_removed.excess_cagr": "가장 많이 번 5종목을 뺐을 때의 연 초과 성과",
    "top_names_removed.removed": "뺀 종목 수",
    "delisting_zero.excess_cagr": "상장폐지 종목을 전액 손실로 봤을 때의 연 초과 성과",
    "delisting_zero.delisted_exits": "상장폐지로 정리한 수",
    "capacity.share_over_1pct": "10억 원일 때 하루 거래대금의 1%를 넘게 사는 매매의 비율",
    "random_pick.beats_share": "신호 대신 아무 종목이나 산 전략들을 이 전략이 이긴 비율. 95% 아래면 우연과 구별되지 않는다",
    "random_pick.draws": "무작위로 돌린 횟수",
    "random_pick.random_mean_cagr": "아무 종목이나 산 전략들의 비용을 빼기 전 평균 연수익률",
    "random_pick.own_cagr_before_cost": "이 전략의 비용을 빼기 전 연수익률",
    "market_beta.beta": "비교 기준이 1만큼 움직일 때 이 전략이 움직이는 정도",
    "market_beta.alpha": "시장을 따라 오른 몫을 뺀 연 수익",
}


def meaning(key: str) -> str:
    parts = key.split(".")
    if parts[0] == "check" or parts[1] == "gate":
        return MEANS.get(".".join(parts[1:]), "")
    if len(parts) == 2:
        return MEANS.get(parts[1], "")
    who = {"strategy": "전략", "benchmark": "비교 기준"}
    if parts[2] == "year":
        return f"{parts[3]}년 {who[parts[4]]} 수익률"
    side = who.get(parts[2], "")
    return " ".join(x for x in (f"{RUNS.get(parts[1], parts[1])}일 때" if parts[1] != "simple" else "단순 버전의", side,
                                MEANS.get(parts[-1], "")) if x)


def gate_line(gate: str, value: float | None, threshold: float | None, detail: str) -> str:
    if value is None or threshold is None or gate in ("min_sample", "after_cost", "rebuttals_resolved"):
        return detail
    value, threshold = (format_number(f"x.gate.{gate}", v) for v in (value, threshold))
    return f"{detail}. 값 {value}, 기준 {threshold}"


def fill(text: str, numbers: dict[str, float]) -> str:
    def value(m: re.Match) -> str:
        shown = format_number(m[1], numbers[m[1]])
        return shown if "%" in shown else shown + m[2]  # 모델이 ID 뒤에 %를 또 붙이면 "27.5%%"가 된다

    return re.sub(ID.pattern + "(%?p?)", value, text)


def cited(*texts: str) -> list[str]:
    return list(dict.fromkeys(k for t in texts for k in ID.findall(t)))
