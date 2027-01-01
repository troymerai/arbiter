"""말로 적은 전략의 대기열. 회원이 화면 앞에서 기다리므로 검증보다 먼저 처리한다."""

from __future__ import annotations

from collections.abc import Callable

from psycopg.types.json import Jsonb

from arbiter.contracts import Proposal
from arbiter.jobs.worker import MAX_ATTEMPTS, STALE_MINUTES, Queue

WAITING = f"(status = 'queued' OR (status = 'running' AND heartbeat_at < now() - interval '{STALE_MINUTES} minutes'))"
CLAIM = f"""
UPDATE drafts SET status = 'running', worker = %(worker)s, heartbeat_at = now(), attempts = attempts + 1
WHERE id = (SELECT id FROM drafts WHERE attempts < {MAX_ATTEMPTS} AND {WAITING}
            ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED)
RETURNING id, text, answers, attempts"""
GIVE_UP = f"UPDATE drafts SET status = 'failed', finished_at = now() WHERE attempts >= {MAX_ATTEMPTS} AND {WAITING}"


def draft_once(queue: Queue, make: Callable[[str, list[dict], str], Proposal]) -> str | None:
    """글 하나를 규칙으로 옮긴다. 없으면 None, 있으면 결과 상태."""
    queue.conn.execute(GIVE_UP)
    row = queue.conn.execute(CLAIM, {"worker": queue.worker}).fetchone()
    if row is None:
        return None
    draft, text, answers, attempts = row
    try:
        proposal, status = make(text, answers, f"d{draft}"), "ready"
    except Exception as exc:  # 오류 내용은 작업 PC의 콘솔에만 남긴다. 회원의 글은 적지 않는다
        print(f"글 {draft}번을 옮기지 못했습니다 ({type(exc).__name__})", flush=True)
        proposal, status = None, "failed" if attempts >= MAX_ATTEMPTS else "queued"
    queue.conn.execute(
        "UPDATE drafts SET status = %s, proposal = %s, finished_at = CASE WHEN %s = 'queued' THEN NULL ELSE now() END "
        "WHERE id = %s AND worker = %s AND status = 'running'",
        (status, Jsonb(proposal.model_dump(mode="json")) if proposal else None, status, draft, queue.worker))
    return status
