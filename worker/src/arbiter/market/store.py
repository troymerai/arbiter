"""시세 읽기와 봉인 구간 잠금.

clean/에는 봉인 구간의 자료가 아예 없다. 봉인 구간은 open_sealed()로만 읽고,
판결 단계에서 규칙마다 한 번만 열린다. 연 사실은 지워지지 않는 기록으로 남는다.
"""

from __future__ import annotations

import datetime as dt
import json
import os
from dataclasses import dataclass
from pathlib import Path

import polars as pl

from arbiter.settings import CLEAN, DATA, SEALED


class SealError(PermissionError):
    pass


@dataclass(frozen=True)
class Market:
    """백테스트에 넣는 자료 한 벌."""

    prices: pl.DataFrame  # clean.finish()의 칸
    riskfree: pl.DataFrame  # date, rate (연율)
    version: str


def load_clean(kind: str = "stock", folder: Path = CLEAN) -> Market:
    version = json.loads((folder / "version.json").read_text())["version"]
    return Market(pl.read_parquet(folder / f"{kind}.parquet"), pl.read_parquet(folder / "cd91.parquet"), version)


def open_sealed(rule_hash: str, *, stage: str, kind: str = "stock", clean: Path = CLEAN, sealed: Path = SEALED,
                ledger: Path = DATA / "seal_ledger") -> Market:
    if stage != "verdict":
        raise SealError(f"봉인 구간은 판결 단계에서만 엽니다 (지금: {stage})")
    ledger.mkdir(parents=True, exist_ok=True)
    try:  # 파일을 새로 만들 때만 성공한다. 이미 있으면 한 번 연 것이다
        handle = os.open(ledger / f"{rule_hash}.json", os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise SealError(f"{rule_hash}는 이미 봉인 구간을 한 번 열었습니다") from exc
    with os.fdopen(handle, "w", encoding="utf-8") as out:
        json.dump({"rule_hash": rule_hash, "opened_at": dt.datetime.now(dt.UTC).isoformat()}, out)
    base = load_clean(kind, clean)
    prices = pl.concat([base.prices, pl.read_parquet(sealed / f"{kind}.parquet")]).sort("code", "date")
    rate = pl.concat([base.riskfree, pl.read_parquet(sealed / "cd91.parquet")]).sort("date")
    return Market(prices, rate, base.version + "+sealed")
