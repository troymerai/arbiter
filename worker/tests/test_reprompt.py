"""옛 지시문과 새 지시문의 비교가 공평한지, 기준대로 결론을 내는지."""

from __future__ import annotations

from collections import Counter

import pytest

from arbiter.agents.shapes import DEFECTS
from arbiter.llm.client import Trace
from arbiter.quality import reprompt, sets
from arbiter.quality.structures import done_rows
from tests.fake_llm import FakeLLM


def test_the_second_set_is_sealed_and_balanced():
    assert sets.fingerprint(reprompt.SET) == reprompt.SEALED  # 새 지시문을 쓴 뒤에는 문제를 고치지 않는다
    assert sets.set_problems(reprompt.SET) == []
    flawed = Counter(i.defect for i in reprompt.items() if i.defect)
    assert flawed == dict.fromkeys(DEFECTS, 6) and len(reprompt.items()) == 180
    assert Counter(c["topic"] for c in sets.load(reprompt.SET)["clean"]) == dict.fromkeys(DEFECTS, 6)
    old = sets.load("test.v1.yaml")["pairs"] + sets.load("practice.v1.yaml")["pairs"]
    new = sets.load(reprompt.SET)
    assert not {p["strategy"] for p in old} & {p["strategy"] for p in new["pairs"] + new["clean"]}


def test_a_doubt_about_something_unwritten_becomes_a_concern():
    got = reprompt.GroundedRebuttal.model_validate({"defects": [
        {"weakness": "survivorship", "evidence": "지금 있는 회사만 썼다고 적혀 있다.", "basis": "written"},
        {"weakness": "unadjusted_price", "evidence": "합병을 고쳤는지 적혀 있지 않다.", "basis": "missing"},
        {"weakness": "capacity", "evidence": "사는 금액이 크다.", "basis": "written"}]})
    assert [d.weakness.value for d in got.defects] == ["survivorship"]
    assert [c.weakness.value for c in got.concerns] == ["unadjusted_price", "capacity"]


def test_both_wordings_see_the_same_text_in_mixed_order():
    todo = sets.pair_items("practice.v1.yaml")
    order = list(reprompt.tasks(todo))
    assert len(order) == len({t.key for t in order}) == len(todo) * 2 * 3
    firsts = [order[i].wording for i in range(0, len(order), 2)]
    assert {order[i].item.item_id == order[i + 1].item.item_id for i in range(0, len(order), 2)} == {True}
    assert 20 < firsts.count("old") < 52
    both = reprompt.wordings()
    assert "그 차이를 적는다" in both["old"].text and "그 차이를 적는다" not in both["new"].text
    assert "basis" not in both["old"].shape.model_json_schema()["$defs"]["Defect"]["properties"]


def test_a_stopped_run_continues_and_refuses_other_questions(tmp_path):
    llm = FakeLLM(blind_rebuttal={"defects": [{"weakness": "look_ahead", "evidence": "나중 값을 썼다.", "basis": "missing"}],
                                  "concerns": []})
    todo, path, trace = sets.pair_items("practice.v1.yaml")[:2], tmp_path / "a.jsonl", Trace("t", tmp_path)
    assert reprompt.run_all(llm, trace, todo, path, repeats=1, minutes=0, log=lambda _: None) is False
    assert reprompt.run_all(llm, trace, todo, path, repeats=1, log=lambda _: None) is True
    rows = {r["key"]: r for r in done_rows(path)}
    assert len(rows) == 4 and rows["1|old|p01-clean"]["said"] == ["look_ahead"] and rows["1|new|p01-clean"]["said"] == []
    with pytest.raises(SystemExit, match="새 파일"):
        reprompt.run_all(llm, trace, todo[:1], path, repeats=1, log=lambda _: None)


def rows(old_alarms: int, new_alarms: int, old_found: int, new_found: int) -> list[dict]:
    """정상 120개와 결함 60개를 세 번씩. 앞에서부터 정한 수만큼 의심하거나 찾는다."""
    def row(w: str, pair: str, defect: str | None, hit: bool, k: int) -> dict:
        return {"repeat": k, "wording": w, "pair": pair, "defect": defect, "answered": True, "seconds": 20.0,
                "said": [defect or "selection"] if hit else [], "right": hit if defect else not hit}
    return [row(w, f"c{i}", None, i < n, k) for w, n in (("old", old_alarms), ("new", new_alarms))
            for i in range(120) for k in (1, 2, 3)] + [
            row(w, f"f{i}", "selection", i < n, k) for w, n in (("old", old_found), ("new", new_found))
            for i in range(60) for k in (1, 2, 3)]


@pytest.mark.parametrize(("counts", "fewer", "kept"), [
    ((20, 6, 58, 58), True, True), ((20, 18, 58, 58), False, True), ((7, 6, 58, 58), False, True), ((20, 6, 58, 50), True, False)])
def test_the_new_wording_is_used_only_when_both_bars_are_met(counts, fewer, kept):
    got = reprompt.summary(rows(*counts))
    assert (got["fewer_false_alarms"], got["finds_as_well"], got["use_new"]) == (fewer, kept, fewer and kept)
    text = reprompt.report(rows(*counts))
    assert ("새 지시문을 쓴다" in text) is (fewer and kept) and f"{counts[1] * 3}/360" in text
