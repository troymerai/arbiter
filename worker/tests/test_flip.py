"""판정이 뒤집힐 조건은 코드가 쓴다. 못 넘은 관문마다 하나씩, 지금 값과 함께."""

from __future__ import annotations

from arbiter.agents.flip import CHECKS, flip_conditions
from arbiter.agents.polish import polish
from arbiter.contracts import GateResult, Rebuttal
from arbiter.engine.checks import CATALOG


def gate(name, outcome, value=None, threshold=None, detail=""):
    return GateResult(gate=name, outcome=outcome, value=value, threshold=threshold, detail=detail)


def doubt(status, check):
    return Rebuttal(rebuttal_id="b1", stage="blind", weakness="capacity", claim="c", predicted_symptom="p", check=check, status=status)


SEALED = gate("sealed", "not_run")


def test_every_failed_gate_and_open_doubt_gets_one_condition():
    gates = [gate("min_sample", "hold", 40, 100, "매매 40건, 3개 연도에서 발생"), gate("after_cost", "reject", -0.024, 0),
             gate("deflated_sharpe", "hold", 0.7074, 0.95), gate("param_neighbors", "reject", 0.3, 0.7),
             gate("simple_version", "hold", -0.195, 0), gate("best_year_out", "hold", -0.143, 0),
             gate("rebuttals_resolved", "hold", 2, 0), gate("tuned_rule", "hold"), SEALED]
    said = flip_conditions("reject", gates, [doubt("confirmed", "top_names_removed"), doubt("open", None), doubt("refuted", "capacity")])
    assert said[0] == "비용을 2배로 잡아도 비교 기준보다 더 번다. 지금은 비교 기준보다 연 2.4%p 덜 번다."  # 기각한 관문이 먼저다
    assert said[1] == "숫자를 조금 바꾼 이웃 규칙 가운데 70% 이상이 비교 기준을 이긴다. 지금은 30%이다."
    assert said[2] == "매매가 100건 이상 나오고 4개 연도 이상에 걸친다. 지금은 매매 40건, 3개 연도이다."
    assert "95% 이상이다. 지금은 70.7%이다." in said[3] and "13.3% 덜 불어났다" in said[5]
    assert CHECKS["top_names_removed"] in said and CHECKS["capacity"] not in said and len(said) == 9
    assert all(polish(x) == x for x in said)


def test_only_the_sealed_period_is_left_when_every_gate_is_passed():
    assert flip_conditions("pass", [gate("after_cost", "pass", 0.1, 0), SEALED], []) == \
        ["봉인 구간(2026년)에서 비교 기준보다 덜 벌면 기각으로 바뀐다."]
    assert flip_conditions("pass", [gate("sealed", "pass", 0.1, 0)], []) == []


def test_every_check_has_a_condition():
    assert CHECKS.keys() == CATALOG.keys()
