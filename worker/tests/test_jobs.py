"""대기열과 기록장. 진짜 PostgreSQL의 arbiter_test에서 돈다(표는 web의 시험이 만든다)."""

from __future__ import annotations

import json
import uuid

import psycopg
import pytest

from arbiter.agents.backtester import SegmentBacktester
from arbiter.agents.graph import Flow
from arbiter.jobs import worker
from arbiter.jobs.trials import TrialLedger
from arbiter.jobs.verify import Verifier, pg_checkpointer, run_flow
from arbiter.settings import REPO, pg_dsn
from tests.fake_llm import FakeLLM

pytestmark = [pytest.mark.db, pytest.mark.xdist_group("db")]
DSN = pg_dsn(db="arbiter_test")


@pytest.fixture(scope="module")
def web():
    try:
        conn = psycopg.connect(pg_dsn("arbiter_web", "arbiter_test"), autocommit=True, connect_timeout=2)
        conn.execute("SELECT 1 FROM verify_queue LIMIT 1")
    except psycopg.Error:
        pytest.skip("arbiter_test가 준비되지 않았다. ops/web.ps1 test를 먼저 돌린다")
    yield conn
    conn.close()


@pytest.fixture
def owner():
    with psycopg.connect(pg_dsn("arbiter_owner", "arbiter_test"), autocommit=True) as conn:
        conn.execute("UPDATE verify_queue SET status = 'failed' WHERE status IN ('queued', 'running')")
        yield conn


def example(family: str) -> dict:
    raw = json.loads((REPO / "contracts/examples/strategy-spec.momentum.json").read_text(encoding="utf-8"))
    return raw | {"family": family}


def submit(web, spec: dict) -> int:
    member = web.execute("INSERT INTO members (email, password_hash, display_name) VALUES (%s, 'x', '시험') RETURNING id",
                         (f"{uuid.uuid4()}@example.test",)).fetchone()[0]
    strategy = web.execute("INSERT INTO strategies (owner_id, name, family, version, spec) VALUES (%s, 's', 'f', 1, %s) "
                           "RETURNING id", (member, json.dumps(spec))).fetchone()[0]
    return web.execute("INSERT INTO verify_queue (strategy_id) VALUES (%s) RETURNING id", (strategy,)).fetchone()[0]


def state(web, job: int) -> tuple:
    return web.execute("SELECT status, attempts, error FROM verify_queue WHERE id = %s", (job,)).fetchone()


def test_job_goes_from_queue_to_both_ledgers(web, owner, random_market, tmp_path, monkeypatch):
    monkeypatch.setattr("arbiter.agents.graph.Trace", lambda run_id: __import__("arbiter.llm.client").llm.client.Trace(
        run_id, tmp_path))
    family = f"t{uuid.uuid4().hex[:8]}"
    job = submit(web, example(family))
    queue = worker.Queue(DSN, "w1")
    with pg_checkpointer(DSN) as saver, TrialLedger(DSN) as ledger:
        verify = Verifier(FakeLLM(), ledger, saver, load=lambda _: random_market)
        run = f"test-{uuid.uuid4().hex}"
        assert worker.work_once(queue, lambda s, _: verify(s, run)) == "done"
        assert worker.work_once(queue, verify) is None
    assert state(web, job)[0] == "done"
    row = web.execute("SELECT family, verdict, draft, report ->> 'headline' FROM verdict_ledger WHERE queue_id = %s",
                      (job,)).fetchone()
    assert row[0] == family and row[2] is True and row[3]
    assert web.execute("SELECT count(*) FROM trial_ledger WHERE family = %s", (family,)).fetchone()[0] == 1


def test_two_workers_never_take_the_same_job(web, owner):
    jobs = {submit(web, example("queue_test")) for _ in range(2)}
    a, b = worker.Queue(DSN, "a"), worker.Queue(DSN, "b")
    assert {a.claim()[0], b.claim()[0]} == jobs and a.claim() is None


def test_silent_worker_loses_the_job_and_cannot_finish_it(web, owner):
    job = submit(web, example("queue_test"))
    dead, alive = worker.Queue(DSN, "dead"), worker.Queue(DSN, "alive")
    assert dead.claim()[0] == job and alive.claim() is None
    owner.execute("UPDATE verify_queue SET heartbeat_at = now() - interval '6 minutes' WHERE id = %s", (job,))
    assert alive.claim()[0] == job
    dead.fail(job, "늦은 실패", True)
    assert state(web, job)[0] == "running"


def test_bad_spec_fails_at_once_and_errors_stop_after_three_tries(web, owner):
    queue = worker.Queue(DSN, "w")
    bad = submit(web, {"spec_version": "1"})
    assert worker.work_once(queue, None) == "failed" and "명세가 맞지 않습니다" in state(web, bad)[2]
    job = submit(web, example("queue_test"))

    def broken(spec, run_id):
        raise OSError("자료 파일이 없다")

    assert [worker.work_once(queue, broken) for _ in range(4)] == ["retry", "retry", "failed", None]
    assert state(web, job)[:2] == ("failed", 3) and "자료 파일이 없다" in state(web, job)[2]


def test_resumes_in_postgres_after_a_crash(web, random_market, tmp_path):
    """2차 반박에서 프로그램이 죽은 뒤, 새 프로그램이 앞 단계를 다시 부르지 않고 이어 간다."""
    from arbiter.contracts import StrategySpec

    spec, run = StrategySpec.model_validate(example("queue_test")), f"test-{uuid.uuid4().hex}"
    tester = SegmentBacktester(random_market)

    class Dies(FakeLLM):
        def complete(self, agent, *a, **kw):
            if agent == "informed_rebuttal":
                raise KeyboardInterrupt
            return super().complete(agent, *a, **kw)

    with pg_checkpointer(DSN) as saver, pytest.raises(KeyboardInterrupt):
        run_flow(Flow(Dies(), tester, tmp_path), spec, run, 1, saver)
    fresh = FakeLLM()
    with pg_checkpointer(DSN) as saver:
        out = run_flow(Flow(fresh, tester, tmp_path), spec, run, 1, saver)
    assert out["report"]["verdict"] and not fresh.said_to("design") and not fresh.said_to("blind_rebuttal")


@pytest.mark.parametrize("sql", ["UPDATE trial_ledger SET family = 'x'", "DELETE FROM trial_ledger",
                                 "UPDATE verdict_ledger SET verdict = 'pass'", "DELETE FROM verdict_ledger",
                                 "INSERT INTO members (email, password_hash, display_name) VALUES ('a', 'b', 'c')",
                                 "UPDATE verify_queue SET strategy_id = 1"])
def test_worker_role_cannot_rewrite_history(web, sql):
    with psycopg.connect(DSN, autocommit=True) as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute(sql)


def test_same_rule_counts_once_and_new_rules_add_up(web, random_market):
    from arbiter.contracts import StrategySpec

    family = f"t{uuid.uuid4().hex[:8]}"
    one = StrategySpec.model_validate(example(family))
    raw = example(family)
    raw["universe"]["count"] = 200
    two = StrategySpec.model_validate(raw)
    result = SegmentBacktester(random_market).evaluate(one, 1)
    with TrialLedger(DSN) as ledger:
        assert ledger.count_with(one, result.segment) == 1
        assert ledger.record(one, result.model_copy(update={"result_id": uuid.uuid4().hex}))
        assert ledger.count_with(one, result.segment) == 1 and ledger.count_with(two, result.segment) == 2
