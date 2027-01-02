"""품질 문제지와 채점."""

from __future__ import annotations

import pytest

from arbiter.agents.rule_shapes import Interpretation
from arbiter.agents.shapes import DEFECTS, BlindRebuttal
from arbiter.quality import sets
from arbiter.quality.run import call_stats, solve_pairs
from tests.fake_llm import FakeLLM


def test_practice_set_is_usable_and_covers_every_defect():
    assert sets.set_problems("practice.v1.yaml") == []
    assert {p["defect"] for p in sets.load("practice.v1.yaml")["pairs"]} == set(DEFECTS)


def test_grading_needs_the_right_defect_and_silence_on_clean_ones():
    flawed, clean = sets.pair_items("practice.v1.yaml")[:2]
    right = BlindRebuttal(defects=[{"weakness": flawed.defect, "evidence": "근거", "basis": "written"}])
    wrong = "selection" if flawed.defect != "selection" else "survivorship"
    other = BlindRebuttal(defects=[{"weakness": wrong, "evidence": "근거", "basis": "written"}])
    assert sets.grade_item(flawed, right)["right"] and not sets.grade_item(flawed, other)["right"]
    assert sets.grade_item(clean, BlindRebuttal())["right"] and not sets.grade_item(clean, other)["right"]
    assert not sets.grade_item(clean, None)["right"]
    total = sets.summarize([sets.grade_item(flawed, right), sets.grade_item(clean, other)])
    assert (total["found"], total["false_alarms"]) == (1, 1)


def test_the_answer_never_shows_in_the_question():
    for item in sets.pair_items("practice.v1.yaml"):
        assert item.defect is None or item.defect not in item.text
        assert "flawed" not in item.text and "결함" not in item.text


@pytest.mark.parametrize("order, ok", [("low", True), ("high", False)])
def test_interpretation_grading(order, ok):
    expect = next(i["expect"] for i in sets.load("interpret.v1.yaml")["items"] if i["id"] == "s04")
    answer = Interpretation(name="반전", rule={"type": "rank", "by": {"kind": "return", "n": 5}, "order": order,
                                             "top_n": 30, "rebalance": "weekly"})
    assert (sets.grade_interpretation(expect, answer) == []) is ok
    assert sets.grade_interpretation("unsupported", answer)
    assert not sets.grade_interpretation("unsupported", Interpretation(name="RSI", rule=None, unsupported=["RSI"]))


def test_solving_keeps_going_when_an_answer_is_broken(tmp_path):
    from arbiter.llm.client import Trace

    llm = FakeLLM(blind_rebuttal=["{", "{", {"defects": [], "concerns": []}])
    trace = Trace("t", tmp_path)
    out = solve_pairs(llm, trace, sets.pair_items("practice.v1.yaml")[:2], log=lambda _: None)
    assert out["summary"]["unanswered"] == 1 and call_stats(trace.rows())["json_failed_twice"] == 1


def test_child_process_dies_with_its_parent(tmp_path):
    """작업 서버가 갑자기 꺼져도 모델 서버가 GPU를 붙들고 남지 않는다."""
    import subprocess
    import sys
    import time

    if sys.platform != "win32":
        pytest.skip("Windows에서만")
    code = ("import subprocess, sys, time; from arbiter.llm.memory import die_together;"
            "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']);"
            "job = die_together(int(p._handle)); print(p.pid, job is not None, flush=True); time.sleep(60)")
    parent = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    pid, assigned = parent.stdout.readline().split()
    parent.kill()
    for _ in range(50):
        alive = subprocess.run(["tasklist", "/fi", f"PID eq {pid}", "/nh"], capture_output=True).stdout
        if pid.encode() not in alive:
            break
        time.sleep(0.1)
    assert assigned == "True" and pid.encode() not in alive


def test_real_mistakes_are_kept_out_of_the_score():
    real = sets.pair_items("test.v1.yaml", "real_mistakes")
    assert [i.item_id for i in real] == [f"r{n}-{side}" for n in (1, 2, 3) for side in ("flawed", "clean")]
    assert len(sets.pair_items("test.v1.yaml")) == 120 and not any(i.pair.startswith("r") for i in sets.pair_items("test.v1.yaml"))


def test_agents_were_measured_after_the_last_change():
    """프롬프트나 에이전트 코드를 바꿨으면 arbiter-quality practice로 다시 잰다."""
    from arbiter.jobs.verify import prompts_mark

    path = sets.FOLDER / "measured.yaml"
    assert path.exists(), "아직 한 번도 재지 않았다"
    assert sets.load(path.name)["agents"] == prompts_mark()


def test_a_mark_made_only_of_digits_stays_text(tmp_path, monkeypatch):
    """지문이 8334처럼 숫자뿐이면 YAML이 수로 읽어서, 방금 재고도 안 쟀다고 나왔다."""
    import yaml

    from arbiter.jobs import verify
    from arbiter.quality.run import note_measured

    monkeypatch.setattr(verify, "prompts_mark", lambda: "8334")
    note_measured({"model": "m", "pairs": {"summary": {"found": 12, "flawed": 12, "false_alarms": 0, "clean": 12}}},
                  tmp_path / "m.yaml")
    assert yaml.safe_load((tmp_path / "m.yaml").read_text(encoding="utf-8"))["agents"] == "8334"
