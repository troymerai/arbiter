"""대기열과 기록장. 진짜 PostgreSQL의 arbiter_test에서 돈다(표는 web의 시험이 만든다)."""

from __future__ import annotations

import json
import random
import threading
import time
import uuid
from contextlib import contextmanager

import psycopg
import pytest

from arbiter.agents.backtester import SegmentBacktester
from arbiter.agents.graph import Flow
from arbiter.jobs import worker
from arbiter.jobs.trials import TrialLedger
from arbiter.jobs.verify import Verifier, pg_checkpointer, run_flow
from arbiter.llm.server import GpuBusy
from arbiter.llm.turn import Turn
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
    """부를 때마다 결과는 같고 지문만 다른 규칙을 만든다. 앞 시험의 판결을 다시 쓰지 않게 하려는 것이다."""
    raw = json.loads((REPO / "contracts/examples/strategy-spec.momentum.json").read_text(encoding="utf-8"))
    raw["rule"]["filters"] = [{"left": {"kind": "close"}, "op": ">", "right": random.random()}]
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
    family = f"t{uuid.uuid4().hex[:8]}"  # 낸 사람이 적은 계열 이름은 쓰지 않는다
    raw = example(family)
    job = submit(web, raw)
    queue = worker.Queue(DSN, "w1")
    with pg_checkpointer(DSN) as saver, TrialLedger(DSN) as ledger:
        verify = Verifier(FakeLLM(), ledger, saver, load=lambda _: random_market)
        run = f"test-{uuid.uuid4().hex}"
        told = []
        assert worker.work_once(queue, lambda s, _, stage: verify(s, run, stage), told.append) == "done"
        assert len(told) == 1 and f"검증 {job}번이 끝났습니다" in told[0].short and family not in told[0].short
        assert worker.work_once(queue, verify) is None
    assert state(web, job)[0] == "done"
    row = web.execute("SELECT family, verdict, draft, report ->> 'headline', rule_hash FROM verdict_ledger "
                      "WHERE queue_id = %s", (job,)).fetchone()
    assert row[0] == "momentum" and row[2] is True and row[3]
    page, stage = web.execute("SELECT l.page, q.stage FROM verdict_ledger l JOIN verify_queue q ON q.id = l.queue_id "
                              "WHERE q.id = %s", (job,)).fetchone()
    assert page["headline"] == row[3] and page["equity"] and stage == "보고서 작성 중"
    assert web.execute("SELECT count(*) FROM trial_ledger WHERE rule_hash = %s", (row[4],)).fetchone()[0] == 1

    again = submit(web, raw | {"name": "이름만 바꾼 규칙", "original_text": "말도 바꿨다"})
    assert worker.work_once(queue, None, told.append) == "done"  # 검증을 부르지 않고 앞의 판결을 쓴다
    page, old, spec = web.execute("SELECT page, reused_from, report -> 'spec' FROM verdict_ledger WHERE queue_id = %s",
                                  (again,)).fetchone()
    assert old and page["headline"] == row[3] and page["name"] == "이름만 바꾼 규칙" and page["original_text"] == "말도 바꿨다"
    assert "이미 검증해서" in page["facts"][-1] and spec["name"] == "이름만 바꾼 규칙"
    assert web.execute("SELECT count(*) FROM trial_ledger WHERE rule_hash = %s", (row[4],)).fetchone()[0] == 1

    looked = submit(web, raw | {"tuned_on_past_results": True})  # 과거를 보고 고쳤다고 하면 판정 기준이 달라진다
    with pg_checkpointer(DSN) as saver, TrialLedger(DSN) as ledger:
        verify = Verifier(FakeLLM(), ledger, saver, load=lambda _: random_market)
        assert worker.work_once(queue, lambda s, _, stage: verify(s, f"{run}-2", stage), told.append) == "done"
    assert web.execute("SELECT reused_from FROM verdict_ledger WHERE queue_id = %s", (looked,)).fetchone()[0] is None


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


def test_a_job_whose_worker_keeps_dying_is_closed_and_told(web, owner):
    job, told = submit(web, example("queue_test")), []
    owner.execute("UPDATE verify_queue SET status = 'running', attempts = 3, heartbeat_at = now() - interval '6 minutes' "
                  "WHERE id = %s", (job,))
    queue = worker.Queue(DSN, "w")
    assert worker.work_once(queue, None, told.append) is None and worker.work_once(queue, None, told.append) is None
    assert [x.short for x in told] == [f"검증 {job}번을 멈췄습니다. 작업 서버가 3번 꺼졌습니다."] and told[0].failed and state(web, job)[0] == "failed"


@pytest.mark.parametrize("after, times", [(300, 0), (0, 1)])
def test_operator_is_told_once_when_another_program_keeps_the_gpu(web, owner, monkeypatch, after, times):
    """Tracer와 번갈아 쓰느라 잠깐 기다리는 것은 알리지 않는다."""
    job, told, naps = submit(web, example("queue_test")), [], []

    @contextmanager
    def busy():
        raise GpuBusy("GPU 메모리가 모자랍니다")
        yield

    def nap(seconds):
        naps.append(seconds)
        if len(naps) == 3:
            raise KeyboardInterrupt

    monkeypatch.setenv("ARBITER_DB", "arbiter_test")
    monkeypatch.setattr("arbiter.llm.server.running", busy)
    monkeypatch.setattr("arbiter.notify.notify", told.append)
    monkeypatch.setattr(worker, "listen_in_background", threading.Event)
    monkeypatch.setattr(worker, "GPU_TOLD_AFTER", after)
    monkeypatch.setattr(worker.time, "sleep", nap)
    assert worker.work_forever() == 0
    assert naps == [worker.GPU_SECONDS] * 3 and len([t for t in told if "GPU" in t]) == times and state(web, job)[0] == "queued"


@pytest.mark.parametrize("waiting", [True, False])
def test_gpu_is_given_up_early_when_tracer_waits(web, owner, monkeypatch, tmp_path, waiting):
    submit(web, {"spec_version": "1"})  # 명세가 틀려 바로 끝나는 일감
    turn, tracer, held = Turn(tmp_path), Turn(tmp_path, "tracer"), []

    @contextmanager
    def running():
        begin = time.monotonic()
        assert turn.take() and (not waiting or not tracer.take())
        yield None
        turn.give()
        held.append(time.monotonic() - begin)
        raise KeyboardInterrupt

    monkeypatch.setenv("ARBITER_DB", "arbiter_test")
    monkeypatch.setattr("arbiter.llm.server.running", running)
    monkeypatch.setattr("arbiter.llm.server.TURN", turn)
    monkeypatch.setattr("arbiter.notify.notify", lambda text: True)
    monkeypatch.setattr(worker, "listen_in_background", threading.Event)
    assert worker.work_forever(idle_seconds=0.05, stay_seconds=2, quiet_seconds=0.3) == 0
    assert held[0] < 1.5 if waiting else held[0] >= 2


def test_bad_spec_fails_at_once_and_errors_stop_after_three_tries(web, owner):
    queue = worker.Queue(DSN, "w")
    bad = submit(web, {"spec_version": "1"})
    assert worker.work_once(queue, None) == "failed" and "명세가 맞지 않습니다" in state(web, bad)[2]
    job = submit(web, example("queue_test"))

    def broken(spec, run_id, stage):
        raise OSError("자료 파일이 없다")

    told = []
    assert [worker.work_once(queue, broken, told.append) for _ in range(4)] == ["retry", "retry", "failed", None]
    assert len(told) == 1 and "3번 실패해 멈췄습니다 (OSError)" in told[0].short  # 다시 해 볼 때는 알리지 않는다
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
    two = StrategySpec.model_validate(example(family))
    result = SegmentBacktester(random_market).evaluate(one, 1)
    with TrialLedger(DSN) as ledger:
        assert ledger.count_with(one, result.segment) == 1
        assert ledger.record(one, result.model_copy(update={"result_id": uuid.uuid4().hex}))
        assert ledger.count_with(one, result.segment) == 1 and ledger.count_with(two, result.segment) == 2


def test_words_become_a_proposal_and_failures_stop(web, owner):
    from arbiter.agents.rule_shapes import Interpretation
    from arbiter.contracts import StrategySpec
    from arbiter.jobs.drafts import draft_once
    from arbiter.jobs.interpret import propose

    def write(answers: str = "[]") -> int:
        member = web.execute("INSERT INTO members (email, password_hash, display_name) VALUES (%s, 'x', '시험') RETURNING id",
                             (f"{uuid.uuid4()}@example.test",)).fetchone()[0]
        return web.execute("INSERT INTO drafts (owner_id, text, answers) VALUES (%s, '많이 오른 것을 산다', %s) RETURNING id",
                           (member, answers)).fetchone()[0]

    owner.execute("UPDATE drafts SET status = 'failed' WHERE status IN ('queued', 'running')")
    rule = StrategySpec.model_validate(example("momentum")).rule
    queue, seen = worker.Queue(DSN, "w"), []

    def make(text, answers, run_id):
        seen.append((text, answers))
        with TrialLedger(DSN) as ledger:
            return propose(Interpretation(name="모멘텀", rule=rule, questions=["며칠 동안인가?"]), text, answers, ledger)

    first, second = write(), write('[{"question": "며칠 동안인가?", "answer": "250일"}]')
    assert [draft_once(queue, make) for _ in range(3)] == ["ready", "ready", None]
    a, b = (web.execute("SELECT proposal FROM drafts WHERE id = %s", (i,)).fetchone()[0] for i in (first, second))
    assert a["questions"] == ["며칠 동안인가?"] and b["questions"] == [] and a["rule"] and a["trials"] >= 0
    assert a["spec"]["family"] == "momentum" and a["rule_hash"] == b["rule_hash"] and "250일" in b["spec"]["original_text"]
    assert seen[1][1][0]["answer"] == "250일"

    def broken(text, answers, run_id):
        raise OSError

    lost = write()
    assert [draft_once(queue, broken) for _ in range(4)] == ["queued", "queued", "failed", None]
    assert web.execute("SELECT status, proposal FROM drafts WHERE id = %s", (lost,)).fetchone() == ("failed", None)


def test_the_number_of_holdings_is_told_as_it_is():
    from arbiter.jobs.interpret import slots_told

    told = "한 번에 담는 종목 수는 말에 없어 20종목까지로 두었다."
    fine = ["한 달은 20거래일로 두었다.", "최대 종목 수는 10종목으로 두었다."]
    assert slots_told(fine, 10) == fine
    for line, kept in (("최대 종목 수는 말에 없어 제한하지 않았다.", []),
                       ("익절과 최대 종목 수는 말이 없어 비워 두었다.", ["익절은 말이 없어 비워 두었다."]),
                       ("손절·익절·최대 종목 수는 말에 없어 쓰지 않았다.", ["손절·익절은 말에 없어 쓰지 않았다."])):
        assert slots_told([fine[0], line], 20) == [fine[0], *kept, told] and slots_told([line], None) == [line]
