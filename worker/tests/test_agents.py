from __future__ import annotations

import datetime as dt
import json

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from arbiter.agents import report_text as rt
from arbiter.agents.backtester import SegmentBacktester
from arbiter.agents.graph import Flow, settle, start_state
from arbiter.contracts import VerdictReport

from .fake_llm import GOOD, FakeLLM
from .specs import BREAKOUT, spec


@pytest.fixture(scope="module")
def tester(random_market):
    return SegmentBacktester(random_market, "confirm", dt.date(2022, 1, 1), dt.date(2025, 9, 30))


def go(llm, tester, tmp_path, **kw):
    flow = Flow(llm, tester, tmp_path).build(InMemorySaver())
    return flow.invoke(start_state("t1", spec(BREAKOUT), trial_count=7, **kw), {"configurable": {"thread_id": "t1"}})


def test_flow_reaches_a_valid_report(tester, tmp_path):
    llm = FakeLLM()
    out = go(llm, tester, tmp_path)
    report = VerdictReport.model_validate(out["report"])
    assert report.draft and report.gates[-1].outcome == "not_run"
    assert "confirm.base.excess_cagr" in report.cited_numbers
    assert "{{" not in json.dumps(out["report"], ensure_ascii=False)
    assert set(out["checks"]) == {"subperiods", "regime_split", "top_names_removed", "delisting_zero"}
    assert any("peek_2026" in f for f in out["failures"])  # 목록에 없는 검사는 거부
    assert out["rounds"] == 1


@pytest.mark.parametrize("agent", ["design", "blind_rebuttal"])
def test_blind_agents_never_receive_results(tester, tmp_path, agent):
    """1차 반박과 검증 설계에 실제로 보낸 글에 백테스트 결과나 시도 횟수가 없다."""
    llm = FakeLLM()
    out = go(llm, tester, tmp_path)
    sent = llm.said_to(agent)
    numbers = tester.evaluate(spec(BREAKOUT), 7).numbers()
    assert sent
    for word in ("confirm.", "check.", "cagr", "sharpe", "excess", "trial_count", "result_id", "숫자 (ID"):
        assert word not in sent, word
    for key, value in numbers.items():
        shown = rt.format_number(key, value)
        if len(shown) >= 5:
            assert shown not in sent, (key, shown)
    assert out["result"]["result_id"] not in sent


def test_no_agent_ever_sees_the_sealed_period(tester, tmp_path):
    llm = FakeLLM()
    go(llm, tester, tmp_path)
    assert not any("sealed." in x["user"] for x in llm.seen)


def test_backtester_refuses_sealed_prices(random_market):
    import polars as pl

    from arbiter.market.store import Market

    moved = Market(random_market.prices.with_columns(pl.col("date").dt.offset_by("1y")), random_market.riskfree, "x")
    with pytest.raises(PermissionError):
        SegmentBacktester(moved, "confirm")


def test_extra_rounds_stop_at_two(tester, tmp_path):
    names = [["delisting_zero"], ["capacity"], ["market_beta"], ["large_caps_only"]]
    rounds = [GOOD["informed_rebuttal"] | {"request_checks": n} for n in names]
    out = go(FakeLLM(informed_rebuttal=rounds), tester, tmp_path)
    assert out["rounds"] == 2 and "market_beta" not in out["checks"]


def test_agent_cannot_drop_a_doubt_without_evidence():
    checks = {"a": {"suspicious": True}, "b": {"suspicious": False}}
    assert settle("refuted", "a", checks) == "confirmed"
    assert settle("refuted", "b", checks) == "refuted"
    assert settle("refuted", "c", checks) == "open"
    assert settle("confirmed", "b", checks) == "confirmed"


def test_agent_cannot_raise_a_verdict(tester, tmp_path):
    """모델이 '통과'라고 써도 판정은 관문이 정한다."""
    llm = FakeLLM(verdict=GOOD["verdict"] | {"headline": "통과! 아주 좋은 전략"})
    out = go(llm, tester, tmp_path)
    assert out["report"]["verdict"] != "pass"
    assert "아주 좋은" not in out["report"]["headline"]
    assert "정해진 문장으로 대신함" in out["failures"][-1]


@pytest.mark.parametrize("bad, word", [
    ("연 12.3% 벌었다", "숫자를 직접"), ("{{confirm.base.magic}} 벌었다", "목록에 없는 ID"),
    ("收益이 좋았다", "한국어가 아닌"), ("지금 사세요", "매매를 권하는"),
    ("해마다 {{x.loss_excess}} 더 벌었다", "마이너스인데")])
def test_report_text_rules(bad, word):
    numbers = {"x.loss_excess": -0.05, "confirm.base.excess_cagr": 0.1}
    assert any(word in p for p in rt.problems(bad, numbers, rt.allowed_numbers("250일")))
    assert rt.problems("250일 신고가는 2022년에 {{confirm.base.excess_cagr}} 앞섰다", numbers,
                       rt.allowed_numbers("250일")) == []


def test_bad_sentence_is_rewritten_once(tester, tmp_path):
    llm = FakeLLM(verdict=[GOOD["verdict"] | {"headline": "해마다 99.9% 벌었다"}, GOOD["verdict"]])
    out = go(llm, tester, tmp_path)
    assert out["report"]["headline"] == GOOD["verdict"]["headline"]
    assert "앞서 쓴 글의 문제" in llm.said_to("verdict")


def test_broken_json_is_retried_and_model_failure_does_not_stop_the_run(tester, tmp_path):
    out = go(FakeLLM(blind_rebuttal=['{"defects": 3}', GOOD["blind_rebuttal"]]), tester, tmp_path)
    assert len(out["rebuttals"]) == 2
    out = go(FakeLLM(blind_rebuttal=RuntimeError("꺼짐")), tester, tmp_path)
    assert out["report"]["report_id"] == "vr-t1" and any("blind_rebuttal" in f for f in out["failures"])


def test_resumes_from_the_stage_that_stopped(tester, tmp_path):
    """백테스트에서 꺼졌다 켜지면, 앞의 두 에이전트를 다시 부르지 않고 이어서 한다."""

    class Flaky:
        broken = True

        def evaluate(self, *a):
            if self.broken:
                raise KeyboardInterrupt
            return tester.evaluate(*a)

        def checks(self, *a):
            return tester.checks(*a)

    saver, flaky, llm = InMemorySaver(), Flaky(), FakeLLM()
    config = {"configurable": {"thread_id": "t2"}}
    graph = Flow(llm, flaky, tmp_path).build(saver)
    with pytest.raises(KeyboardInterrupt):
        graph.invoke(start_state("t2", spec(BREAKOUT)), config)
    calls = len(llm.seen)
    flaky.broken = False
    graph = Flow(llm, flaky, tmp_path).build(saver)
    out = graph.invoke(None, config)
    assert out["report"]["report_id"] == "vr-t2"
    assert {x["agent"] for x in llm.seen[calls:]} == {"informed_rebuttal", "verdict"}


def test_every_call_is_kept_word_for_word(tester, tmp_path):
    from arbiter.llm.client import Trace

    go(FakeLLM(), tester, tmp_path)
    rows = [r for r in Trace("t1", tmp_path).rows() if "text" in r]
    assert {r["agent"] for r in rows} == {"design", "blind_rebuttal", "informed_rebuttal", "verdict"}
    for r in rows:
        assert r["system"] and r["user"] and r["text"] and r["prompt_version"].endswith(".md") and "seconds" in r


def test_one_bad_sentence_is_dropped_and_the_rest_is_kept(tester, tmp_path):
    good = dict(GOOD["verdict"], reasons=["비용을 빼면 연 {{confirm.base.excess_cagr}} 차이였다.",
                                          "두 번째 이유다. 나머지 796건은 모두 졌다."],
                headline="비용 관문을 통과하지 못했다")
    out = go(FakeLLM(verdict=[good]), tester, tmp_path)
    if out["report"]["verdict"] == "pass":
        return
    assert out["report"]["reasons"][1] == "두 번째 이유다."
    assert any("뺐다" in f for f in out["failures"])


def test_check_names_become_korean_but_ids_stay():
    from arbiter.agents.report_text import plain_names

    text = plain_names("market_beta로 보면 {{check.market_beta.alpha}} 남는다")
    assert text == "시장 몫 빼기로 보면 {{check.market_beta.alpha}} 남는다"


@pytest.mark.parametrize("finding, expect", [
    ("좋아 보인다", "open"), ("{{check.capacity.share_over_1pct}}만 넘었다", "refuted"),
    ("{{check.capacity.share_over_1pct}}이고 {{check.random_pick.beats_share}}였다", "open")])
def test_doubt_without_a_paired_check_needs_clean_evidence(finding, expect):
    from arbiter.agents.graph import settle

    checks = {"capacity": {"suspicious": False}, "random_pick": {"suspicious": True}}
    assert settle("refuted", None, checks, finding) == expect


def test_text_cut_by_the_length_limit_ends_at_a_full_sentence():
    from arbiter.agents.shapes import LONGEST, finish_sentence

    long = ("비용을 빼면 남지 않는다. " * 100)[:LONGEST]
    assert finish_sentence(long).endswith("않는다.") and len(finish_sentence(long)) > LONGEST - 20
    assert finish_sentence("짧은 글") == "짧은 글"


def test_blind_claim_in_the_report_has_no_foreign_words(tester, tmp_path):
    concern = GOOD["blind_rebuttal"]["concerns"][0] | {"claim": "오르는 장에만 기댄다. 구간을 써placing 나누지 않았다."}
    out = go(FakeLLM(blind_rebuttal=[{"defects": [], "concerns": [concern]}]), tester, tmp_path)
    assert out["report"]["rebuttals"][0]["claim"] == "오르는 장에만 기댄다."


def test_fields_a_factor_does_not_use_are_ignored_in_model_answers():
    from arbiter.agents.rule_shapes import Interpretation

    entry = {"left": {"kind": "close", "n": 1, "skip": 0}, "op": ">", "right": {"kind": "highest_close", "n": 250, "skip": 1}}
    rule = Interpretation.model_validate({"name": "신고가", "rule": {"type": "event", "entry": [entry], "hold_days": 20, "stop_loss": -0.05}}).rule
    assert (rule.entry[0].left.n, rule.entry[0].right.n, rule.entry[0].right.skip) == (None, 250, 0)
    assert rule.stop_loss == 0.05  # "5% 손절"을 -0.05로 적어도 뜻은 하나다


def test_the_same_condition_said_backwards_is_the_same_rule():
    from arbiter.agents.rule_shapes import Interpretation

    low, close = {"kind": "lowest_close", "n": 20}, {"kind": "close"}

    def made(left, op, right):
        rule = {"type": "event", "entry": [{"left": left, "op": op, "right": right}], "hold_days": 5}
        return Interpretation.model_validate({"name": "하향 돌파", "rule": rule}).rule

    assert made(low, "cross_above", close) == made(close, "cross_below", low)
    assert made(close, ">", low).entry[0].op == ">"


def test_the_model_may_not_leave_out_a_field():
    """기본값이 있는 칸이라도 빼먹으면 찾은 결함이 사라진다."""
    from arbiter.agents.rule_shapes import Interpretation
    from arbiter.agents.shapes import BlindRebuttal
    from arbiter.llm.client import every_field

    assert every_field(BlindRebuttal.model_json_schema())["required"] == ["defects", "concerns"]
    made = every_field(Interpretation.model_json_schema())
    assert set(made["$defs"]["EventRule"]["required"]) == set(made["$defs"]["EventRule"]["properties"])


def test_a_worry_is_not_counted_as_a_defect(tester, tmp_path):
    answer = {"defects": [{"weakness": "weak_rationale", "evidence": "왜 통하는지 적지 않았다."},
                          {"weakness": "survivorship", "evidence": "남은 종목만 썼다."}], "concerns": []}
    out = go(FakeLLM(blind_rebuttal=answer), tester, tmp_path, method="지금 있는 종목만 썼다.")
    assert [d["weakness"] for d in out["blind"]["defects"]] == ["survivorship"]
    assert [c["weakness"] for c in out["blind"]["concerns"]] == ["weak_rationale"]


def test_rule_tuned_on_past_results_never_passes(tester, tmp_path):
    state = start_state("t1", spec(BREAKOUT).model_copy(update={"tuned_on_past_results": True}), trial_count=1)
    out = Flow(FakeLLM(), tester, tmp_path).build(InMemorySaver()).invoke(state, {"configurable": {"thread_id": "t1"}})
    assert out["report"]["verdict"] != "pass"
    assert {g["gate"]: g["outcome"] for g in out["report"]["gates"]}["tuned_rule"] == "hold"


def test_check_that_says_nothing_neither_confirms_nor_clears():
    checks = {"top_names_removed": {"suspicious": True, "moot": True}}
    assert settle("confirmed", "top_names_removed", checks) == settle("refuted", "top_names_removed", checks) == "open"


def test_missing_percent_signs_are_filled_in():
    percents = rt.percent_only("값 71.6%, 기준 95.0%, 기준 70%", "이동평균 20일, 최대 20%")
    assert percents == {"71.6", "95.0", "95", "70"}
    said = "기준은 70이다. 71.6으로 95.0에 못 미친다. 95% 아래다. 70번 돌렸다. 20일선이다."
    assert rt.with_percent(said, percents) == "기준은 70%이다. 71.6%으로 95.0%에 못 미친다. 95% 아래다. 70번 돌렸다. 20일선이다."


def test_a_unit_written_twice_shows_once():
    numbers = {"a.beats_share": 0.275, "a.excess_cagr": -0.024, "a.trades": 12.0}
    said = "비율 {{a.beats_share}}%이고 {{a.excess_cagr}}%p이며 {{a.trades}}건이다"
    assert rt.fill(said, numbers) == "비율 27.5%이고 -2.4%p이며 12건이다"


def test_problems_the_engine_prevents_are_not_raised_against_it(tester, tmp_path):
    """우리 엔진은 거래정지 종목을 사지 않는다. 그렇게 가정했다고 보고서에 적히면 틀린 말이다."""
    from arbiter.agents.shapes import ENGINE_PREVENTS, NewDoubt, Weakness

    halted = {"weakness": "halt_or_limit_fill", "claim": "멈춘 종목도 산다.", "predicted_symptom": "주문이 밀린다.", "check": None}
    answer = {"defects": [], "concerns": [halted, GOOD["blind_rebuttal"]["concerns"][0]]}
    plain = go(FakeLLM(blind_rebuttal=answer), tester, tmp_path)
    assert "halt_or_limit_fill" not in {r["weakness"] for r in plain["rebuttals"]}
    assert any("엔진이 이미 막는" in f for f in plain["failures"])
    given = go(FakeLLM(blind_rebuttal=answer), tester, tmp_path, method="멈춘 종목도 산 것으로 했다.")
    assert "halt_or_limit_fill" in {r["weakness"] for r in given["rebuttals"]}
    kinds = set(NewDoubt.model_json_schema()["properties"]["weakness"]["enum"])
    assert kinds | ENGINE_PREVENTS == {w.value for w in Weakness} and not kinds & ENGINE_PREVENTS


@pytest.mark.parametrize("headline, label", [("기각", True), ("시험 — 판결: 판단 보류", True),
                                             ("비용을 두 배로 보면 남는 것이 없어 기각했다.", False)])
def test_headline_must_carry_a_reason(tester, tmp_path, headline, label):
    from arbiter.agents.graph import only_a_label

    assert only_a_label(headline, "시험") is label
    if label:
        out = go(FakeLLM(verdict=GOOD["verdict"] | {"headline": "판결"}), tester, tmp_path)
        assert "넘지 못해" in out["report"]["headline"]


def test_finding_does_not_contradict_the_check(tester, tmp_path):
    """검사가 의심스러운데 에이전트가 "나타나지 않았다"고 쓰면, 보고서에는 검사 결과를 적는다."""
    out = go(FakeLLM(), tester, tmp_path)
    row = next(r for r in out["rebuttals"] if r["rebuttal_id"] == "b1")
    if out["checks"]["regime_split"]["suspicious"]:
        assert row["status"] == "confirmed" and row["finding"].startswith("검사 결과가 의심스러움")
    else:
        assert row["status"] == "refuted"


def test_a_forgotten_answer_does_not_leave_a_finished_check_open(tester, tmp_path):
    silent = GOOD["informed_rebuttal"] | {"findings": []}
    out = go(FakeLLM(informed_rebuttal=silent), tester, tmp_path)
    for r in out["rebuttals"]:
        if r["check"] in out["checks"] and not out["checks"][r["check"]]["moot"]:
            assert r["status"] != "open" and r["finding"]
