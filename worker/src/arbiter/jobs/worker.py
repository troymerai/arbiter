"""대기열에서 일감을 하나씩 받아 검증한다. 작업 PC가 웹 DB에 붙어서 가져가고, 웹은 작업 PC에 접속하지 않는다.

- 한 일감은 한 작업자만 가져간다(FOR UPDATE SKIP LOCKED).
- 도는 동안 1분마다 살아 있다고 적는다. 5분 동안 소식이 없으면 다른 작업자가 이어받는다.
- 이어받은 검증은 LangGraph가 저장한 단계부터 계속한다. 세 번 실패하면 멈추고 이유를 남긴다.
"""

from __future__ import annotations

import json
import os
import platform
import threading
import time
from collections.abc import Callable
from contextlib import contextmanager

import psycopg
from psycopg.types.json import Jsonb
from pydantic import ValidationError

from arbiter.contracts import StrategySpec, VerdictReport
from arbiter.settings import pg_dsn, redact

BEAT_SECONDS = 60
STALE_MINUTES = 5
MAX_ATTEMPTS = 3

CLAIM = f"""
UPDATE verify_queue SET status = 'running', worker = %(worker)s, heartbeat_at = now(), attempts = attempts + 1, error = NULL
WHERE id = (SELECT id FROM verify_queue
            WHERE attempts < {MAX_ATTEMPTS}
              AND (status = 'queued' OR (status = 'running' AND heartbeat_at < now() - interval '{STALE_MINUTES} minutes'))
            ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED)
RETURNING id, strategy_id, attempts"""
GIVE_UP = f"""
UPDATE verify_queue SET status = 'failed', finished_at = now(), error = '작업 서버가 {MAX_ATTEMPTS}번 멈췄습니다'
WHERE status = 'running' AND attempts >= {MAX_ATTEMPTS} AND heartbeat_at < now() - interval '{STALE_MINUTES} minutes'"""


class Queue:
    def __init__(self, dsn: str | None = None, worker: str | None = None):
        self.dsn = dsn or pg_dsn()
        self.conn = psycopg.connect(self.dsn, autocommit=True, connect_timeout=5)
        self.worker = worker or f"{platform.node()}-{os.getpid()}"

    def claim(self) -> tuple[int, int, dict, int] | None:
        self.conn.execute(GIVE_UP)
        row = self.conn.execute(CLAIM, {"worker": self.worker}).fetchone()
        if row is None:
            return None
        spec = self.conn.execute("SELECT spec FROM strategies WHERE id = %s", (row[1],)).fetchone()[0]
        return row[0], row[1], spec, row[2]

    @contextmanager
    def beating(self, job: int):
        stop = threading.Event()

        def beat() -> None:
            with psycopg.connect(self.dsn, autocommit=True) as conn:
                while not stop.wait(BEAT_SECONDS):
                    conn.execute("UPDATE verify_queue SET heartbeat_at = now() WHERE id = %s AND worker = %s",
                                 (job, self.worker))

        thread = threading.Thread(target=beat, daemon=True)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join(5)

    def finish(self, job: int, strategy: int, out: dict) -> None:
        """기록장에 한 줄을 더하고 일감을 닫는다. 둘은 함께 되거나 함께 안 된다."""
        report = VerdictReport.model_validate(out["report"])
        with self.conn.transaction():
            closed = self.conn.execute(
                "UPDATE verify_queue SET status = 'done', finished_at = now() WHERE id = %s AND worker = %s "
                "AND status = 'running'", (job, self.worker))
            if closed.rowcount != 1:
                raise RuntimeError("다른 작업자가 이어받은 일감입니다")
            self.conn.execute(
                "INSERT INTO verdict_ledger (queue_id, strategy_id, rule_hash, family, verdict, draft, report, result) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                (job, strategy, report.spec.rule_hash(), report.spec.family, report.verdict, report.draft,
                 Jsonb(out["report"]), Jsonb(out["result"])))

    def fail(self, job: int, reason: str, final: bool) -> None:
        self.conn.execute(
            "UPDATE verify_queue SET status = %s, error = %s, finished_at = CASE WHEN %s THEN now() END "
            "WHERE id = %s AND worker = %s",
            ("failed" if final else "queued", redact(reason)[:300], final, job, self.worker))

    def close(self) -> None:
        self.conn.close()


def work_once(queue: Queue, verify: Callable[[StrategySpec, str], dict]) -> str | None:
    """일감 하나를 처리한다. 없으면 None, 있으면 결과 상태."""
    got = queue.claim()
    if got is None:
        return None
    job, strategy, raw, attempts = got
    try:
        spec = StrategySpec.model_validate(raw)
    except ValidationError as exc:  # 다시 해도 같으니 바로 끝낸다
        first = exc.errors()[0]
        queue.fail(job, f"명세가 맞지 않습니다: {'.'.join(map(str, first['loc']))} {first['msg']}", True)
        return "failed"
    try:
        with queue.beating(job):
            out = verify(spec, f"q{job}")
        queue.finish(job, strategy, out)
        return "done"
    except Exception as exc:
        final = attempts >= MAX_ATTEMPTS
        queue.fail(job, f"{type(exc).__name__}: {exc}", final)
        return "failed" if final else "retry"


def work_forever(idle_seconds: float = 20, stay_seconds: float = 300) -> int:
    """일감이 오면 모델을 켜고, 5분 동안 일감이 없으면 꺼서 GPU를 비운다."""
    from arbiter.jobs.trials import TrialLedger
    from arbiter.jobs.verify import Verifier, pg_checkpointer, save
    from arbiter.llm.server import GpuBusy, running

    queue = Queue()
    print(f"대기열을 봅니다 ({queue.worker}). 멈추려면 Ctrl+C", flush=True)
    waiting = "SELECT count(*) FROM verify_queue WHERE status = 'queued' OR (status = 'running' AND " \
              f"heartbeat_at < now() - interval '{STALE_MINUTES} minutes')"
    try:
        while True:
            if not queue.conn.execute(waiting).fetchone()[0]:
                time.sleep(idle_seconds)
                continue
            try:
                with running() as llm, pg_checkpointer() as saver, TrialLedger() as ledger:
                    verifier, last = Verifier(llm, ledger, saver), time.monotonic()

                    def verify(spec: StrategySpec, run_id: str, verifier=verifier) -> dict:
                        out = verifier(spec, run_id)
                        save(out)
                        return out

                    while time.monotonic() - last < stay_seconds:
                        state = work_once(queue, verify)
                        if state:
                            print(json.dumps({"state": state}, ensure_ascii=False), flush=True)
                            last = time.monotonic()
                        else:
                            time.sleep(idle_seconds)
            except GpuBusy as exc:  # 일감은 그대로 두고 GPU가 빌 때까지 기다린다
                print(exc, flush=True)
                time.sleep(300)
    except KeyboardInterrupt:
        return 0
    finally:
        queue.close()
