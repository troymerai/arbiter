"""뒤에서 도는 일이 마지막으로 움직인 때를 남긴다. 웹의 운영 기록 화면이 읽는다."""

from __future__ import annotations

import psycopg

from arbiter.settings import pg_dsn, redact


def beat(name: str, note: str = "", ok: bool = True, conn: psycopg.Connection | None = None) -> bool:
    """남기지 못해도 하던 일은 멈추지 않는다."""
    try:
        if conn is None:
            with psycopg.connect(pg_dsn(), autocommit=True, connect_timeout=5) as own:
                return beat(name, note, ok, own)
        conn.execute("INSERT INTO beats (name, ok, note) VALUES (%s, %s, %s) ON CONFLICT (name) "
                     "DO UPDATE SET at = now(), ok = excluded.ok, note = excluded.note", (name, ok, redact(note)[:300]))
        return True
    except psycopg.Error as exc:
        print(f"움직인 기록을 남기지 못했습니다 ({type(exc).__name__})", flush=True)
        return False
