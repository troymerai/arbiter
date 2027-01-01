"""판정이 뒤집힐 수 있는 조건. 못 넘은 관문과 풀리지 않은 반박을 보고 코드가 쓴다.

모델에게 맡겼더니 "무작위 비교를 더 돌리면"처럼 일어날 수 없는 조건을 적었다. 확인 구간의 값은 바뀌지 않으므로,
조건은 모두 새로 쌓이는 자료까지 넣어 다시 쟀을 때의 이야기다.
"""

from __future__ import annotations

import math

from arbiter.agents.report_text import format_number
from arbiter.contracts import GateOutcome, GateResult, Rebuttal
from arbiter.settings import load_config

INTRO = "이미 나온 값은 바뀌지 않는다. 새로 쌓인 자료까지 넣어 분기마다 다시 쟀을 때 아래를 모두 채워야 통과로 바뀐다."
CHECKS = {
    "execution_delay": "신호를 하루 더 늦게 따라 해도 비교 기준보다 더 번다.",
    "regime_split": "시장이 오른 달과 내린 달 모두에서 비교 기준을 앞선다.",
    "subperiods": "기간을 반으로 나눠도 양쪽 모두에서 비교 기준을 앞선다.",
    "large_caps_only": "거래가 활발한 절반의 종목만 써도 비교 기준보다 더 번다.",
    "top_names_removed": "가장 많이 번 5종목을 빼도 비교 기준보다 더 번다.",
    "delisting_zero": "상장폐지된 종목을 전액 손실로 봐도 비교 기준보다 더 번다.",
    "capacity": "10억 원을 굴려도 하루 거래대금의 1%를 넘게 사는 매매가 10% 아래로 줄어든다.",
    "random_pick": "아무 종목이나 같은 수만큼 산 전략들을 95% 넘게 이긴다.",
    "market_beta": "시장을 따라 오른 몫을 빼도 수익이 남는다.",
}
SEALED = "그 전에 봉인 구간(2026년)에서 비교 기준보다 덜 벌면 기각으로 바뀐다."


def _less(value: float) -> str:
    return f"지금은 비교 기준보다 연 {-value * 100:.1f}%p 덜 번다."


def _gate(g: GateResult) -> str:
    rules, value = load_config("gates.v1.yaml")["gates"], g.value or 0.0
    shown = [format_number(f"x.gate.{g.gate}", v) for v in (value, g.threshold or 0.0)]
    match g.gate:
        case "min_sample":
            return f"매매가 {shown[1]}건 이상 나오고 {rules['min_sample']['min_years']}개 연도 이상에 걸친다. " \
                   f"지금은 {g.detail.removesuffix('에서 발생')}이다."
        case "after_cost":
            times = rules["after_cost"]["stress_cost_multiplier"]
            return f"비용을 {times:.0f}배로 잡아도 비교 기준보다 더 번다. {_less(value)}"
        case "deflated_sharpe":
            return f"시도 횟수를 반영한 뒤에도 우연이 아닐 확률이 {shown[1]} 이상이다. 지금은 {shown[0]}이다."
        case "param_neighbors":
            return f"숫자를 조금 바꾼 이웃 규칙 가운데 {shown[1]} 이상이 비교 기준을 이긴다. 지금은 {shown[0]}이다."
        case "simple_version":
            return f"추가 조건을 뺀 핵심 규칙만으로도 비교 기준보다 더 번다. {_less(value)}"
        case "best_year_out":
            return f"가장 좋았던 해를 빼도 나머지 기간에 비교 기준을 앞선다. " \
                   f"지금은 그 기간에 비교 기준보다 {-math.expm1(value) * 100:.1f}% 덜 불어났다."
        case "tuned_rule":
            return "규칙을 정한 뒤에 새로 쌓인 자료만으로 모든 관문을 넘는다."
    return ""


def flip_conditions(verdict: str, gates: list[GateResult], rebuttals: list[Rebuttal]) -> list[str]:
    failed = [g for g in gates if g.outcome in (GateOutcome.rejected, GateOutcome.hold)]
    failed.sort(key=lambda g: g.outcome != GateOutcome.rejected)
    out = [_gate(g) for g in failed]
    left = [r for r in rebuttals if r.status != "refuted"]
    out += [CHECKS[r.check] for r in left if r.check in CHECKS]
    if any(r.check not in CHECKS for r in left):
        out.append("아직 확인하지 못한 반박을 확인할 자료가 생기고, 확인했을 때 문제가 없다.")
    if verdict != "reject" and any(g.gate == "sealed" and g.outcome == GateOutcome.not_run for g in gates):
        out.append(SEALED if failed else "봉인 구간(2026년)에서 비교 기준보다 덜 벌면 기각으로 바뀐다.")
    return [x for x in dict.fromkeys(out) if x]
