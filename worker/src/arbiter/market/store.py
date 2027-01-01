"""시세 읽기와 봉인 구간 잠금.

clean/에는 봉인 구간의 자료가 아예 없다. 봉인 구간은 open_sealed()로만 읽고,
판결 단계에서 규칙마다 한 번만 열린다. 연 사실은 지워지지 않는 기록으로 남는다.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
from dataclasses import dataclass, replace
from pathlib import Path

import polars as pl

from arbiter.contracts import FUNDAMENTAL, INVESTOR
from arbiter.settings import CLEAN, DATA, SEALED


class SealError(PermissionError):
    pass


@dataclass(frozen=True)
class Market:
    """백테스트에 넣는 자료 한 벌."""

    prices: pl.DataFrame  # clean.finish()의 칸
    riskfree: pl.DataFrame  # date, rate (연율)
    version: str
    index: pl.DataFrame | None = None  # date, close (코스피)
    facts: pl.DataFrame | None = None  # fundamentals.COLUMNS의 칸
    facts_version: str = ""
    net: pl.DataFrame | None = None  # date, code, foreign, institution (그날 순매수한 금액, 원)
    sectors: pl.DataFrame | None = None  # code, sector
    net_version: str = ""

    def version_for(self, factors: set[str]) -> str:
        """재무 값이나 수급을 쓰는 전략에만 그 자료의 판을 붙인다."""
        marks = [self.facts_version if factors & FUNDAMENTAL else "",
                 self.net_version if factors & (INVESTOR | {"sector_strength"}) else ""]
        return "+".join([self.version, *filter(None, marks)])


def _mark(name: str, *paths: Path) -> str:
    return f"{name}-{hashlib.sha256(b''.join(p.read_bytes() for p in paths)).hexdigest()[:8]}"


def load_clean(kind: str = "stock", folder: Path = CLEAN) -> Market:
    version = json.loads((folder / "version.json").read_text())["version"]
    index = load_index("KOSPI", folder) if (folder / "index.parquet").exists() else None
    more: dict = {}
    path, net, sectors = folder / "fundamentals.parquet", folder / "investors.parquet", folder / "sectors.parquet"
    if kind == "stock" and path.exists():
        more |= {"facts": pl.read_parquet(path), "facts_version": _mark("facts", path)}
    if kind == "stock" and net.exists():
        more |= {"net": pl.read_parquet(net), "sectors": pl.read_parquet(sectors),
                 "net_version": _mark("investors", net, sectors)}
    return Market(pl.read_parquet(folder / f"{kind}.parquet"), pl.read_parquet(folder / "cd91.parquet"), version, index,
                  **more)


def load_dev(kind: str = "stock", folder: Path = CLEAN) -> Market:
    """탐색 구간(2020~2021)까지만 담은 자료. 그 뒤의 시세, 금리, 지수, 공시, 수급은 아예 들어 있지 않다."""
    from arbiter.market.clean import segment

    whole, last = load_clean(kind, folder), segment("dev")[1]

    def early(frame: pl.DataFrame | None, day: str = "date") -> pl.DataFrame | None:
        return None if frame is None else frame.filter(pl.col(day) <= last)

    return replace(whole, prices=early(whole.prices), riskfree=early(whole.riskfree), index=early(whole.index),
                   facts=early(whole.facts, "known"), net=early(whole.net), version=f"{whole.version}+dev")


def load_index(name: str, folder: Path = CLEAN) -> pl.DataFrame:
    """시장지수의 날짜와 종가."""
    return pl.read_parquet(folder / "index.parquet").filter(pl.col("index") == name).select("date", "close").sort("date")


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
    index = base.index
    if index is not None and (sealed / "index.parquet").exists():
        index = pl.concat([index, load_index("KOSPI", sealed)]).sort("date")
    return Market(prices, rate, base.version + "+sealed", index)
