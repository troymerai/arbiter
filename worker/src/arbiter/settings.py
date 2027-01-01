"""경로와 비밀 값. 비밀 값은 .env에서만 읽고 절대 출력하지 않는다."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import yaml
from dotenv import dotenv_values

REPO = Path(__file__).resolve().parents[3]
DATA = Path(os.environ.get("ARBITER_DATA", r"D:\arbiter-data"))
RAW, CLEAN, SEALED, MODELS, LOGS = (DATA / n for n in ("raw", "clean", "sealed", "models", "logs"))


@lru_cache
def _env() -> dict[str, str]:
    """.env가 없는 곳(서버의 상자, 자동 시험)에서는 .env.example에 있는 이름을 환경 변수에서만 읽는다."""
    names = dict.fromkeys(dotenv_values(REPO / ".env.example"), "")
    values = names | {k: v or "" for k, v in dotenv_values(REPO / ".env").items()}
    return values | {k: v for k, v in os.environ.items() if k in values}


def secret(name: str) -> str:
    """비어 있으면 빈 문자열. 부르는 쪽이 없을 때를 처리한다."""
    return _env().get(name, "").strip()


@lru_cache
def load_config(name: str) -> dict:
    return yaml.safe_load((REPO / "config" / name).read_text(encoding="utf-8"))


def redact(text: str) -> str:
    """오류 문구에 섞인 인증키를 지운다."""
    from urllib.parse import quote

    for value in _env().values():
        if len(value) >= 8:
            text = text.replace(value, "***").replace(quote(value, safe=""), "***")
    return text


def pg_dsn(user: str = "arbiter_worker", db: str | None = None) -> str:
    db = db or os.environ.get("ARBITER_DB", "arbiter")  # 웹도 같은 이름의 변수를 읽는다
    host = os.environ.get("ARBITER_PG_HOST", "127.0.0.1")
    port = os.environ.get("ARBITER_PG_PORT", "5432")
    return f"host={host} port={port} dbname={db} user={user} password={secret('POSTGRES_PASSWORD')}"
