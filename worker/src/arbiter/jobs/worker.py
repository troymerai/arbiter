"""대기열에서 일감을 하나씩 받아 검증한다. 작업 PC가 웹 DB에 붙어서 가져가고, 웹은 작업 PC에 접속하지 않는다.

- 한 일감은 한 작업자만 가져간다(FOR UPDATE SKIP LOCKED).
- 도는 동안 1분마다 살아 있다고 적는다. 5분 동안 소식이 없으면 다른 작업자가 이어받는다.
- 이어받은 검증은 LangGraph가 저장한 단계부터 계속한다. 세 번 실패하면 멈추고 이유를 남긴다.
"""

from __future__ import annotations

import datetime as dt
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

from arbiter.beats import beat
from arbiter.contracts import StrategySpec, VerdictReport
from arbiter.family import with_family
from arbiter.jobs.report_page import make_page
from arbiter.settings import load_config, pg_dsn, redact
from arbiter.subscribers import VERDICT, Done, failed_text, listen_in_background, tell_done, tell_guest, verdict_text

BEAT_SECONDS = 60
STALE_MINUTES = 5
MAX_ATTEMPTS = 3
GPU_SECONDS = 10  # GPU가 비었는지 이만큼마다 다시 본다
GPU_TOLD_AFTER = 300  # Tracer와 번갈아 쓰느라 1~2분 기다리는 것은 늘 있는 일이다. 이보다 길어지면 운영자에게 알린다
STANDARDS = {"gates": "gates.v1.yaml", "segments": "segments.v1.yaml", "costs": "costs.kr.yaml"}
OWN_WORDS = ("name", "original_text", "interpretations", "rule", "equity")
STAGE_KO = {"design": "검증 항목 선정 중", "blind_rebuttal": "백테스트 전 약점 검토 중",
            "backtest": "백테스트 실행 중", "informed_rebuttal": "백테스트 결과 검토 중",
            "verdict": "보고서 작성 중"}

CLAIM = f"""
UPDATE verify_queue SET status = 'running', worker = %(worker)s, heartbeat_at = now(), started_at = now(),
       attempts = attempts + 1, error = NULL, stage = NULL
WHERE id = (SELECT id FROM verify_queue
            WHERE attempts < {MAX_ATTEMPTS}
              AND (status = 'queued' OR (status = 'running' AND heartbeat_at < now() - interval '{STALE_MINUTES} minutes'))
            ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED)
RETURNING id, strategy_id, attempts"""
GIVE_UP = f"""
UPDATE verify_queue SET status = 'failed', finished_at = now(), error = '작업 서버가 {MAX_ATTEMPTS}번 멈췄습니다'
WHERE status = 'running' AND attempts >= {MAX_ATTEMPTS} AND heartbeat_at < now() - interval '{STALE_MINUTES} minutes'
RETURNING id, strategy_id"""


class Queue:
    def __init__(self, dsn: str | None = None, worker: str | None = None):
        self.dsn = dsn or pg_dsn()
        self.conn = psycopg.connect(self.dsn, autocommit=True, connect_timeout=5)
        self.worker = worker or f"{platform.node()}-{os.getpid()}"
        self.last_beat = 0.0

    def alive(self, note: str, conn=None) -> None:
        """운영 기록 화면에 살아 있다고 알린다. 1분에 한 번이면 된다."""
        if time.monotonic() - self.last_beat >= BEAT_SECONDS:
            self.last_beat = time.monotonic()
            beat("worker", note, conn=conn or self.conn)

    def give_up(self) -> list[tuple[int, int]]:
        """작업 서버가 꺼지기를 거듭한 일감을 실패로 닫고 일감과 전략의 번호를 돌려준다."""
        return self.conn.execute(GIVE_UP).fetchall()

    def name(self, strategy: int) -> str:
        return self.conn.execute("SELECT name FROM strategies WHERE id = %s", (strategy,)).fetchone()[0]

    def stopped(self, job: int, strategy: int, why: str) -> Done:
        return Done(job, strategy, f"검증 {job}번{why}", failed_text(self.name(strategy)), failed=True)

    def claim(self) -> tuple[int, int, dict, int] | None:
        row = self.conn.execute(CLAIM, {"worker": self.worker}).fetchone()
        if row is None:
            return None
        spec = self.conn.execute("SELECT spec FROM strategies WHERE id = %s", (row[1],)).fetchone()[0]
        return row[0], row[1], spec, row[2]

    @contextmanager
    def beating(self, job: int):
        stop = threading.Event()

        def keep() -> None:
            with psycopg.connect(self.dsn, autocommit=True) as conn:
                while not stop.wait(BEAT_SECONDS):
                    conn.execute("UPDATE verify_queue SET heartbeat_at = now() WHERE id = %s AND worker = %s",
                                 (job, self.worker))
                    self.alive("검증 중", conn)

        thread = threading.Thread(target=keep, daemon=True)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join(5)

    def stage(self, job: int, name: str) -> None:
        """웹의 진행 상태 칸에 보일 말."""
        self.conn.execute("UPDATE verify_queue SET stage = %s WHERE id = %s AND worker = %s",
                          (STAGE_KO.get(name, name), job, self.worker))

    def earlier(self, spec: StrategySpec) -> tuple[int, dict, dict, dict, dt.date] | None:
        """같은 규칙을 같은 기준으로 이미 판결했으면 그 줄. 규칙은 같아도 앞사람의 글이 섞인 보고서는 쓰지 않는다."""
        row = self.conn.execute(
            "SELECT id, report, result, page, (created_at AT TIME ZONE 'Asia/Seoul')::date FROM verdict_ledger "
            "WHERE rule_hash = %s AND reused_from IS NULL AND page IS NOT NULL ORDER BY id DESC LIMIT 1",
            (spec.rule_hash(),)).fetchone()
        if row is None:
            return None
        old, now = VerdictReport.model_validate(row[1]), {k: load_config(name)["version"] for k, name in STANDARDS.items()}
        same = all(getattr(old.versions, k) == v for k, v in now.items())
        words = json.dumps({k: v for k, v in row[3].items() if k not in OWN_WORDS}, ensure_ascii=False)
        said = old.spec.original_text
        quoted = said != spec.original_text and any(said[i:i + 12] in words for i in range(max(len(said) - 11, 1)))
        return row if same and not quoted and old.spec.tuned_on_past_results == spec.tuned_on_past_results else None

    def reuse(self, job: int, strategy: int, spec: StrategySpec, row: tuple) -> dict:
        source, report, result, page, day = row
        report = report | {"spec": spec.model_dump(mode="json")}
        page = page | {"name": spec.name, "original_text": spec.original_text, "interpretations": spec.interpretations,
                       "facts": [*page["facts"], f"같은 규칙을 {day}에 이미 검증해서 그 판결을 그대로 보여 준다"]}
        self._close(job, strategy, report, result, page, source)
        return report

    def finish(self, job: int, strategy: int, out: dict) -> None:
        """기록장에 한 줄을 더하고 일감을 닫는다. 둘은 함께 되거나 함께 안 된다."""
        report = VerdictReport.model_validate(out["report"])
        page = make_page(report, out["result"], out["checks"]).model_dump(mode="json")
        self._close(job, strategy, out["report"], out["result"], page)

    def _close(self, job: int, strategy: int, raw: dict, result: dict, page: dict, source: int | None = None) -> None:
        report = VerdictReport.model_validate(raw)
        with self.conn.transaction():
            closed = self.conn.execute(
                "UPDATE verify_queue SET status = 'done', finished_at = now() WHERE id = %s AND worker = %s "
                "AND status = 'running'", (job, self.worker))
            if closed.rowcount != 1:
                raise RuntimeError("다른 작업자가 이어받은 일감입니다")
            self.conn.execute(
                "INSERT INTO verdict_ledger "
                "(queue_id, strategy_id, rule_hash, family, verdict, draft, report, result, page, reused_from) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (job, strategy, report.spec.rule_hash(), report.spec.family, report.verdict, report.draft,
                 Jsonb(raw), Jsonb(result), Jsonb(page), source))

    def fail(self, job: int, reason: str, final: bool) -> None:
        self.conn.execute(
            "UPDATE verify_queue SET status = %s, error = %s, finished_at = CASE WHEN %s THEN now() END "
            "WHERE id = %s AND worker = %s",
            ("failed" if final else "queued", redact(reason)[:300], final, job, self.worker))

    def close(self) -> None:
        self.conn.close()


def work_once(queue: Queue, verify: Callable[[StrategySpec, str, Callable[[str], None]], dict],
              tell: Callable[[Done], object] = lambda done: None) -> str | None:
    """일감 하나를 처리한다. 없으면 None, 있으면 결과 상태."""
    for job, strategy in queue.give_up():
        tell(queue.stopped(job, strategy, f"을 멈췄습니다. 작업 서버가 {MAX_ATTEMPTS}번 꺼졌습니다."))
    got = queue.claim()
    if got is None:
        return None
    job, strategy, raw, attempts = got
    begin = time.monotonic()
    try:
        spec = with_family(StrategySpec.model_validate(raw))
    except ValidationError as exc:  # 다시 해도 같으니 바로 끝낸다
        first = exc.errors()[0]
        queue.fail(job, f"명세가 맞지 않습니다: {'.'.join(map(str, first['loc']))} {first['msg']}", True)
        tell(queue.stopped(job, strategy, "을 멈췄습니다. 명세가 형식에 맞지 않습니다."))
        return "failed"
    try:
        if old := queue.earlier(spec):
            report = queue.reuse(job, strategy, spec, old)
        else:
            with queue.beating(job):
                out = verify(spec, f"q{job}", lambda name: queue.stage(job, name))
            queue.finish(job, strategy, out)
            report = out["report"]
    except Exception as exc:
        final = attempts >= MAX_ATTEMPTS
        queue.fail(job, f"{type(exc).__name__}: {exc}", final)
        if final:
            tell(queue.stopped(job, strategy, f"이 {MAX_ATTEMPTS}번 실패해 멈췄습니다 ({type(exc).__name__})."))
        return "failed" if final else "retry"
    minutes = max(round((time.monotonic() - begin) / 60), 1)
    short = f"검증 {job}번이 끝났습니다. 판정은 {VERDICT[report['verdict']]}, 걸린 시간은 {minutes}분입니다."
    tell(Done(job, strategy, short, verdict_text(queue.name(strategy), report["verdict"], report["headline"], minutes)))
    return "done"


def work_forever(idle_seconds: float = 5, stay_seconds: float = 300, quiet_seconds: float = 30) -> int:
    """일감이 오면 모델을 켜고, 5분 동안 일감이 없으면 꺼서 GPU를 비운다. Tracer가 기다리고 있으면 30초만 더 본다."""
    from arbiter.jobs.drafts import WAITING, draft_once
    from arbiter.jobs.interpret import interpret, propose
    from arbiter.jobs.trials import TrialLedger
    from arbiter.jobs.verify import Verifier, pg_checkpointer, save
    from arbiter.llm.client import Trace
    from arbiter.llm.server import TURN, GpuBusy, running
    from arbiter.notify import notify

    queue, listening, blocked, told = Queue(), listen_in_background(), None, False

    def tell(done: Done) -> None:
        tell_done(queue.conn, done)

    print(f"대기열을 봅니다 ({queue.worker}). 멈추려면 Ctrl+C", flush=True)
    waiting = f"SELECT (SELECT count(*) FROM verify_queue WHERE {WAITING}) + (SELECT count(*) FROM drafts WHERE {WAITING})"
    try:
        while True:
            queue.alive("대기 중")
            tell_guest(queue.conn)
            if not queue.conn.execute(waiting).fetchone()[0]:
                time.sleep(idle_seconds)
                continue
            try:
                with running() as llm, pg_checkpointer() as saver, TrialLedger() as ledger:
                    verifier, last, blocked = Verifier(llm, ledger, saver), time.monotonic(), None

                    def verify(spec: StrategySpec, run_id: str, stage, verifier=verifier) -> dict:
                        out = verifier(spec, run_id, stage)
                        save(out)
                        return out

                    def make(text: str, answers: list[dict], run_id: str, llm=llm, ledger=ledger):
                        return propose(interpret(llm, text, answers, Trace(run_id)), text, answers, ledger)

                    while time.monotonic() - last < (quiet_seconds if TURN.wanted() else stay_seconds):
                        queue.alive("대기 중")
                        tell_guest(queue.conn)
                        state = draft_once(queue, make) or work_once(queue, verify, tell)
                        if state:
                            print(json.dumps({"state": state}, ensure_ascii=False), flush=True)
                            last = time.monotonic()
                        else:
                            time.sleep(idle_seconds)
            except GpuBusy as exc:  # 일감은 그대로 두고 GPU가 빌 때까지 기다린다
                queue.alive("GPU 대기 중")
                if blocked is None:
                    print(exc, flush=True)
                    blocked, told = time.monotonic(), False
                if not told and time.monotonic() - blocked >= GPU_TOLD_AFTER:  # 기다리는 사람은 까닭을 모른다
                    told = True
                    notify("맡긴 검증이 있지만 다른 프로그램이 GPU를 쓰고 있어 시작하지 못하고 있습니다.")
                time.sleep(GPU_SECONDS)
    except KeyboardInterrupt:
        return 0
    finally:
        listening.set()
        queue.close()
