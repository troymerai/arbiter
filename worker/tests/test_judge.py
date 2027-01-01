"""사람 채점지와 AI 채점관이 얼마나 맞는지 세는 법."""

from __future__ import annotations

import json

import pytest

from arbiter.quality import judge


def rows():
    out = []
    for p in range(1, 13):
        for side, defect in (("flawed", "selection"), ("clean", None)):
            for s in ("open", "blind"):
                said = ["selection"] if p % 2 else ["look_ahead"]
                out.append({"key": f"1|{s}|p{p:02d}-{side}", "item": f"p{p:02d}-{side}", "defect": defect,
                            "final": {"said": said, "evidence": ["<b>근거</b>"]}})
    return out


def test_people_grade_a_mix_without_seeing_the_structure(tmp_path):
    found = judge.cases(rows(), "practice.v1.yaml")
    chosen = judge.pick(found, 12)
    assert len(chosen) == 12 == len({c["item"] for c in chosen}) and chosen == judge.pick(found, 12)
    assert sum(c["agreed"] for c in chosen) == 6
    page = judge.write_sheet(chosen, tmp_path / "grading-1.html").read_text(encoding="utf-8")
    assert page.count("<section") == 12 and "&lt;b&gt;근거" in page and "<b>근거" not in page
    assert "일반 반박" not in page and "결과를 가린 반박" not in page and "{{" not in page


@pytest.mark.parametrize("human, ai, same, kappa, usable", [
    (["맞음"] * 20 + ["틀림"] * 20, ["맞음"] * 20 + ["틀림"] * 20, 1.0, 1.0, True),
    (["맞음"] * 20 + ["틀림"] * 20, ["맞음"] * 22 + ["틀림"] * 18, 0.95, 0.9, True),
    (["맞음"] * 38 + ["틀림"] * 2, ["맞음"] * 40, 0.95, 0.0, False),  # 모두 맞음이라고만 해도 95%가 된다. 카파가 거른다
    (["맞음"] * 10 + ["틀림"] * 10, ["맞음"] * 10 + ["틀림"] * 10, 1.0, 1.0, False)])  # 20건으로는 모자라다
def test_agreement_needs_more_than_luck(human, ai, same, kappa, usable):
    out = judge.agreement(dict(enumerate(human)), dict(enumerate(ai)))
    assert out["agreement"] == pytest.approx(same) and out["kappa"] == pytest.approx(kappa) and out["usable"] is usable


def test_human_marks_come_as_a_file_or_one_line():
    chosen = [{"case": "가"}, {"case": "나"}, {"case": "다"}]
    want = {"가": "맞음", "나": "틀림", "다": "맞음"}
    assert judge.human_marks(json.dumps(want), chosen) == want == judge.human_marks("oxo\n", chosen)
    with pytest.raises(ValueError):
        judge.human_marks("OX", chosen)
