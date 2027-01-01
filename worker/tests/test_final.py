"""봉인 구간 열기. 진짜 봉인 자료는 건드리지 않고 가짜 시세로만 본다."""

from __future__ import annotations

import datetime as dt
import json
import uuid

import polars as pl
import psycopg
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from psycopg.types.json import Jsonb

from arbiter.agents.backtester import SegmentBacktester
from arbiter.agents.graph import Flow, start_state
from arbiter.contracts import GateOutcome, VerdictReport
from arbiter.jobs import cli
from arbiter.jobs.final import NotAllowed, check_allowed, finalize, finalize_file
from arbiter.jobs.verify import save
from arbiter.market.clean import split_write
from arbiter.market.store import load_clean

from .fake_llm import FakeLLM
from .specs import MOMENTUM, spec


@pytest.fixture(scope="module")
def made(tmp_path_factory, random_market):
    """확인 구간까지 돌린 초안과, 2026년 상반기까지 있는 가짜 시세."""
    root = tmp_path_factory.mktemp("final")
    split_write(random_market.prices.with_columns(pl.col("date").dt.offset_by("6mo")), "stock", root / "clean", root / "sealed")
    rate = pl.DataFrame({"date": [dt.date(2020, 1, 1), dt.date(2026, 1, 5)], "rate": [0.03, 0.03]})
    split_write(rate, "cd91", root / "clean", root / "sealed")
    (root / "clean" / "version.json").write_text(json.dumps({"version": "v"}))
    flow = Flow(FakeLLM(), SegmentBacktester(load_clean(folder=root / "clean")), root).build(InMemorySaver())
    out = flow.invoke(start_state("f1", spec(MOMENTUM), trial_count=1), {"configurable": {"thread_id": "f1"}})
    return root, out


def drafted(made, verdict="hold", tuned=False) -> VerdictReport:
    report = VerdictReport.model_validate(made[1]["report"])
    gates = [g.model_copy(update={"outcome": GateOutcome.hold if g.gate == "best_year_out" and verdict == "hold"
                                 else GateOutcome.passed})
             if g.gate != "sealed" else g for g in report.gates]
    changed = report.spec.model_copy(update={"tuned_on_past_results": tuned})
    return report.model_copy(update={"verdict": verdict, "gates": gates, "spec": changed})


def places(made, tmp_path) -> dict:
    return dict(clean=made[0] / "clean", sealed=made[0] / "sealed", ledger=tmp_path / "ledger")


def test_sealed_result_only_confirms_or_rejects(made, tmp_path):
    done, result = finalize(drafted(made), **places(made, tmp_path))
    excess = result.runs["base"].excess_cagr
    assert result.segment == "sealed" and result.start >= dt.date(2026, 1, 1)
    assert not done.draft and done.verdict == ("hold" if excess > 0 else "reject")
    assert done.gates[-1].gate == "sealed" and done.gates[-1].value == excess
    assert f"{abs(excess) * 100:.1f}%p" in done.reasons[0]


def test_the_same_rule_never_opens_the_seal_twice(made, tmp_path):
    where = places(made, tmp_path)
    finalize(drafted(made), **where)
    with pytest.raises(NotAllowed, match="이미"):
        finalize(drafted(made), **where)


@pytest.mark.parametrize("report", [dict(verdict="reject"), dict(tuned=True)])
def test_seal_stays_shut_when_opening_is_pointless(made, tmp_path, report):
    with pytest.raises(NotAllowed):
        finalize(drafted(made, **report), **places(made, tmp_path))
    assert not (tmp_path / "ledger").exists()


def test_only_three_candidates_in_a_quarter(made, tmp_path):
    for k, day in enumerate(["2026-10-02", "2026-11-02", "2026-12-30"]):
        (tmp_path / f"{k}.json").write_text(json.dumps({"rule_hash": str(k), "opened_at": f"{day}T01:00:00+00:00"}))
    with pytest.raises(NotAllowed, match="분기"):
        check_allowed(drafted(made), tmp_path, dt.date(2026, 12, 31))
    check_allowed(drafted(made), tmp_path, dt.date(2027, 1, 4))


def test_final_report_leaves_the_draft_file_alone(made, tmp_path):
    save(made[1] | {"report": drafted(made).model_dump(mode="json")}, tmp_path)
    draft = tmp_path / "vr-f1.json"
    before = draft.read_bytes()
    page = finalize_file(draft, **places(made, tmp_path))
    assert draft.read_bytes() == before and page.name == "vr-f1-final.html"
    assert "최종 검증 기간(2026년)까지 확인" in page.read_text(encoding="utf-8")


def test_command_does_not_open_the_seal_without_a_typed_answer(made, tmp_path, monkeypatch, capsys):
    save(made[1] | {"report": drafted(made).model_dump(mode="json")}, tmp_path)
    monkeypatch.setattr("arbiter.jobs.final.finalize_file", lambda *a, **k: pytest.fail("열면 안 된다"))
    monkeypatch.setattr("sys.stdin", open(tmp_path / "vr-f1.json", encoding="utf-8"))
    assert cli._final(tmp_path / "vr-f1.json") == 1 and "열지 않았습니다" in capsys.readouterr().out


@pytest.mark.db
@pytest.mark.xdist_group("db")
def test_final_verdict_is_added_next_to_the_draft_in_the_ledger(made, tmp_path):
    from arbiter.settings import pg_dsn

    try:
        conn = psycopg.connect(pg_dsn(db="arbiter_test"), autocommit=True, connect_timeout=2)
        conn.execute("SELECT 1 FROM verdict_ledger LIMIT 1")
    except psycopg.Error:
        pytest.skip("arbiter_test가 준비되지 않았다. ops/web.ps1 test를 먼저 돌린다")
    name = f"vr-{uuid.uuid4().hex}"
    report = drafted(made).model_copy(update={"report_id": name})
    save(made[1] | {"report": report.model_dump(mode="json")}, tmp_path)
    with conn:
        conn.execute("INSERT INTO verdict_ledger (rule_hash, family, verdict, draft, report, result) "
                     "VALUES ('h', 'f', 'hold', true, %s, '{}')", (Jsonb(report.model_dump(mode="json")),))
        finalize_file(tmp_path / f"{name}.json", conn, **places(made, tmp_path))
        rows = conn.execute("SELECT draft, rule_hash, report ->> 'report_id' FROM verdict_ledger "
                            "WHERE report ->> 'report_id' LIKE %s ORDER BY id", (f"{name}%",)).fetchall()
    assert rows == [(True, "h", name), (False, "h", f"{name}-final")]
