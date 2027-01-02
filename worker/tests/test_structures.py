"""세 구조 비교가 공평한지, 멈췄다가 이어지는지, 셈이 맞는지."""

from __future__ import annotations

import json

import pytest

from arbiter.llm.client import Trace
from arbiter.quality import sets, structures
from arbiter.quality.structures import STRUCTURES, difference, result_tables, solve, summary
from tests.fake_llm import FakeLLM

SET = "practice.v1.yaml"


def fake(**kw):
    found = {"weakness": "look_ahead", "evidence": "나중 값을 썼다", "basis": "written"}
    return FakeLLM(blind_rebuttal={"defects": [found], "concerns": []},
                   informed_rebuttal={"defects": [], "reason": "까닭"}, **kw)


@pytest.mark.parametrize("structure", STRUCTURES)
def test_every_structure_gets_the_same_calls_and_settings(tmp_path, structure):
    llm, item = fake(), sets.pair_items(SET)[0]
    out = solve(llm, Trace("t", tmp_path), structure, item, result_tables()["p01"])
    think = [c for c in llm.seen if not c["json"]]
    assert [(c["agent"], c["effort"]) for c in think] == [("blind_rebuttal", "high"), ("informed_rebuttal", "high")]
    assert len(llm.seen) == 4 and out["first"]["right"] and not out["final"]["right"]
    first, last = think
    assert ("연수익률" in first["user"]) is (structure != "blind")  # 결과를 가린 반박만 표를 못 본다
    assert "연수익률" in last["user"] and "나중 값을 썼다" in last["user"]


def test_only_the_role_differs_between_structures():
    def body(text: str) -> str:
        return text.split("\n\n", 1)[1]

    first, last = ({s: f(s) for s in STRUCTURES} for f in (structures.first_prompt, structures.final_prompt))
    assert len({body(x) for x in first.values()}) == 1 and len({body(x) for x in last.values()}) == 1
    assert last["open"] == last["blind"] and len(set(first.values())) == 3


def test_every_question_has_a_table_and_both_sides_share_it():
    tables = result_tables()
    for name in (SET, "test.v1.yaml"):
        assert {i.pair for i in sets.pair_items(name)} <= set(tables)


def test_stopped_run_continues_without_solving_twice(tmp_path):
    path, llm = tmp_path / "s.jsonl", fake()
    assert structures.run_all(llm, Trace("t", tmp_path), SET, 1, path, minutes=0, log=lambda _: None) is False
    first = len(structures.done_rows(path))
    assert structures.run_all(llm, Trace("t", tmp_path), SET, 1, path, log=lambda _: None) is True
    keys = [r["key"] for r in structures.done_rows(path)]
    assert first <= 1 and len(keys) == len(set(keys)) == 24 * 3
    again = len(llm.seen)
    assert structures.run_all(llm, Trace("t", tmp_path), SET, 1, path, log=lambda _: None) and len(llm.seen) == again


def test_answers_from_another_prompt_are_not_mixed_in(tmp_path):
    path, llm = tmp_path / "s.jsonl", fake()
    path.write_text(json.dumps(row("blind", "p01", True) | {"key": "1|blind|p01-flawed", "mark": "옛것"}) + "\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="새 파일"):
        structures.run_all(llm, Trace("t", tmp_path), SET, 1, path, log=lambda _: None)
    assert not llm.seen


def row(structure: str, pair: str, right: bool, repeat: int = 1, defect: str | None = "selection") -> dict:
    answer = {"right": right, "said": [defect] if right and defect else [], "answered": True}
    return {"repeat": repeat, "structure": structure, "pair": pair, "item": f"{pair}-x", "defect": defect,
            "first": answer, "final": answer}


def test_difference_counts_pairs_not_repeats():
    rows = [row(s, f"q{p}", right=s == "blind" or p % 2 == 0, repeat=k)
            for s in STRUCTURES for p in range(20) for k in (1, 2, 3)]
    d = difference(rows, "blind", "open")
    assert d["gap"] == pytest.approx(0.5) and d["pairs"] == 20 and 0.2 < d["low"] < 0.35 and 0.65 < d["high"] < 0.8
    out = summary(rows)
    assert out["structures"]["blind"]["final"]["found"] == 60 and len(out["blind_first_by_repeat"]) == 3


def test_the_report_says_only_what_the_interval_allows():
    rows = [row(s, f"q{p}", right=s != "single" or p % 2 == 0, repeat=k, defect=d)
            for s in STRUCTURES for p in range(60) for d in ("selection", None) for k in (1, 2)]
    text = structures.report(rows, SET)
    assert "| 결과를 가린 반박 | 60/60 (60, 60) | 0/60 (0, 0) | 100.0% | 0 |" in text
    assert "| 결과를 가린 반박 - 일반 반박 | +0.0%p | +0.0%p ~ +0.0%p | 차이가 있다고 말할 수 없다 |" in text
    assert "결과를 가린 반박 - 에이전트 하나 | +50.0%p" in text and "기준을 넘었다" in text
    assert "말할 수 없다." in structures.report(rows[:4], SET)
