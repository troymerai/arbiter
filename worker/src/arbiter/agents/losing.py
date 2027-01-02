"""비교 기준보다 덜 번 전략의 이유. 코드가 숫자를 보고 정해진 문장으로 쓴다.

모델에게 맡겼더니 크게 진 전략에도 "숫자를 조금 바꾸면 이득이 사라진다"처럼 이득이 있던 것으로 적었다.
숫자는 값이 아니라 {{ID}}로 적고, 다른 글과 똑같이 나중에 채운다.
"""

from __future__ import annotations

from arbiter.contracts import BacktestResult, GateOutcome, GateResult
from arbiter.settings import load_config

BEFORE_COST = "check.random_pick.own_cagr_before_cost"


def lost(result: BacktestResult) -> bool:
    return result.runs["base"].excess_cagr <= 0


def losing_reasons(result: BacktestResult, gates: list[GateResult], numbers: dict[str, float]) -> list[str]:
    """못 넘은 관문마다 한 줄. 모자란 표본은 보고서 맨 앞에, 풀리지 않은 반박은 따로 적으므로 여기서는 뺀다."""
    base, needs = result.runs["base"], load_config("gates.v1.yaml")["gates"]
    failed = {g.gate for g in gates if g.outcome in (GateOutcome.rejected, GateOutcome.hold)}
    near = sum(k.startswith("neighbor_") for k in result.runs)

    def n(key: str) -> str:
        return "{{" + (key if key.startswith("check.") else f"{result.segment}.{key}") + "}}"

    out = []
    if "after_cost" in failed:
        times = needs["after_cost"]["stress_cost_multiplier"]
        text = f"비용을 뺀 연 초과 성과가 {n('base.excess_cagr')}로, 비교 기준보다 덜 벌었다. " \
               f"비용을 {times:.0f}배로 잡으면 {n('cost_x2.excess_cagr')}이다."
        if BEFORE_COST in numbers:
            text += f" 비용을 빼기 전 연수익률은 {n(BEFORE_COST)}로 비교 기준의 {n('base.benchmark.cagr')}보다 "
            text += ("낮아서, 비용이 없었더라도 뒤졌다." if numbers[BEFORE_COST] <= base.benchmark.cagr else
                     f"높았지만, 한 해에 자산을 {n('base.turnover_per_year')}번 바꿔 담으며 낸 비용이 그보다 컸다.")
        out.append(text)
    if "best_year_out" in failed:
        behind = sum(mine < bench for mine, bench in base.yearly.values())
        out.append(f"해마다 견주면 {len(base.yearly)}개 연도 가운데 {behind}개 연도에 비교 기준보다 덜 벌었다. "
                   f"비교 기준에 견줘 가장 나았던 해를 빼면 나머지 기간의 차이는 {n('gate.best_year_out')}이다.")
    if "param_neighbors" in failed:
        least = f"{needs['param_neighbors']['min_share_positive']:.0%}"
        out.append(f"규칙의 숫자를 조금씩 바꾼 이웃 규칙 {near}개도 모두 비교 기준보다 덜 벌었다. "
                   "숫자를 잘못 골라서 진 것으로 보기 어렵다." if not numbers[f"{result.segment}.gate.param_neighbors"] else
                   f"규칙의 숫자를 조금씩 바꾼 이웃 규칙 {near}개 가운데 비교 기준을 이긴 비율은 "
                   f"{n('gate.param_neighbors')}로, 기준 {least}에 못 미친다.")
    if "simple_version" in failed and result.runs["simple"].note != "핵심 규칙과 같음":
        out.append(f"추가 조건과 손절, 익절을 뺀 핵심 규칙만 돌려도 연 초과 성과가 {n('gate.simple_version')}이다. "
                   "덧붙인 조건 때문에 진 것이 아니라 핵심 규칙부터 비교 기준에 못 미쳤다.")
    if "deflated_sharpe" in failed:
        out.append(f"금리보다 더 번 것이 우연이 아닐 확률은 {n('gate.deflated_sharpe')}로, 기준 "
                   f"{needs['deflated_sharpe']['min_probability']:.0%}에 못 미친다. "
                   + (f"같은 계열을 {n('trial_count')}번 시험한 것을 반영한 값이다." if result.trial_count > 1 else
                      "같은 계열의 첫 시도라 시험 횟수로 깎은 것은 없다."))
    if "tuned_rule" in failed:
        out.append("과거 성과를 보며 고친 규칙이라, 결과가 좋았더라도 통과할 수 없었다.")
    return out[:5]
