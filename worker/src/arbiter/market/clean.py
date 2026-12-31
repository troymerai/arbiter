"""받은 원본을 백테스트용 시세로 바꾼다.

- clean/에는 봉인 구간 전날까지만 쓴다. 봉인 구간은 sealed/에 따로 쓴다.
- 수정계수는 앞에서부터 쌓는다. 나중에 생긴 분할이 지난 날의 값을 바꾸지 않아 미래 정보가 섞이지 않는다.
- 지수 자료의 '연중 최고·최저'(yrWRcrd*)는 뒤늦게 채워진 연말 값이라 미래 정보다. 그래서 가격 칸만 쓴다.
"""

from __future__ import annotations

import datetime as dt
import gzip
import json
from pathlib import Path

import polars as pl

from arbiter.collect.public_data import read_raw
from arbiter.settings import CLEAN, RAW, SEALED, load_config

NUM = {"clpr": "close", "vs": "vs", "mkp": "open", "hipr": "high", "lopr": "low", "trqu": "volume",
       "trPrc": "value", "mrktTotAmt": "mcap"}


def segment(name: str) -> tuple[dt.date, dt.date | None]:
    seg = load_config("segments.v1.yaml")[name]
    return dt.date.fromisoformat(seg["start"]), dt.date.fromisoformat(seg["end"]) if seg["end"] else None


def raw_days(dataset: str) -> list[dt.date]:
    names = sorted(p.name[:8] for p in (RAW / dataset).glob("*/*.json.gz"))
    return [dt.datetime.strptime(n, "%Y%m%d").date() for n in names]


def day_frame(rows: list[dict], dataset: str) -> pl.DataFrame:
    shares = "lstgStCnt" if dataset == "stock" else "stLstgCnt"
    data = {"date": [r["basDt"] for r in rows], "code": [r["srtnCd"].removeprefix("A") for r in rows],
            "name": [r["itmsNm"] for r in rows],
            "market": [r.get("mrktCtg", "ETF") for r in rows] if dataset == "stock" else ["ETF"] * len(rows)}
    for src, dst in (NUM | {shares: "shares"}).items():
        data[dst] = [float(r[src]) if r.get(src) not in (None, "") else None for r in rows]
    return pl.DataFrame(data, schema_overrides={c: pl.Float64 for c in [*NUM.values(), "shares"]}).with_columns(
        pl.col("date").str.to_date("%Y%m%d"))


def add_adjustment(df: pl.DataFrame) -> pl.DataFrame:
    """기준가(종가 - 전일 대비)와 전날 종가의 차이로 분할, 합병, 권리락을 찾아 앞에서부터 쌓는다."""
    df = df.sort("code", "date").with_columns(
        base=pl.col("close") - pl.col("vs"),
        prev_close=pl.col("close").shift(1).over("code"),
        prev_market=pl.col("market").shift(1).over("code"),
    )
    usable = (
        pl.col("prev_close").is_not_null() & (pl.col("prev_close") > 0) & (pl.col("base") > 0)
        # 코넥스에서 옮겨 온 첫날은 기준가가 공모가라서 이어 붙이지 않는다
        & ~((pl.col("prev_market") == "KONEX") & (pl.col("market") != "KONEX"))
    )
    df = df.with_columns(step=pl.when(usable).then(pl.col("prev_close") / pl.col("base")).otherwise(1.0))
    return df.with_columns(factor=pl.col("step").cum_prod().over("code"))


def finish(df: pl.DataFrame) -> pl.DataFrame:
    """거래가 없던 날은 시가, 고가, 저가가 0으로 온다. halted로 표시하고 종가만 남긴다."""
    halted = (pl.col("volume").fill_null(0) == 0) | (pl.col("open").fill_null(0) == 0)
    return df.with_columns(halted=halted).with_columns(
        *[pl.when(pl.col("halted")).then(None).otherwise(pl.col(c)).alias(c) for c in ("open", "high", "low")],
    ).select("date", "code", "name", "market", "open", "high", "low", "close", "prev_close", "base", "volume",
             "value", "mcap", "shares", "factor", "step", "halted")


def build_index(days: list[dt.date]) -> pl.DataFrame:
    keep = {"코스피": "KOSPI", "코스닥": "KOSDAQ", "코스피 200": "KOSPI200"}
    rows = [
        {"date": d, "index": keep[r["idxNm"]], "close": float(r["clpr"]), "open": float(r["mkp"])}
        for d in days for r in read_raw("index", d) if r["idxNm"] in keep
    ]
    return pl.DataFrame(rows).unique(["date", "index"], keep="first").sort("index", "date")


def split_write(df: pl.DataFrame, name: str, clean: Path = CLEAN, sealed: Path = SEALED) -> dict[str, int]:
    start = segment("sealed")[0]
    parts = {clean: df.filter(pl.col("date") < start), sealed: df.filter(pl.col("date") >= start)}
    for folder, part in parts.items():
        folder.mkdir(parents=True, exist_ok=True)
        part.write_parquet(folder / f"{name}.parquet", compression="zstd")
    return {"clean": parts[clean].height, "sealed": parts[sealed].height}


def data_version(days: list[dt.date]) -> str:
    import hashlib

    digest = hashlib.sha256()
    for name in ("stock.parquet", "etf.parquet", "index.parquet", "cd91.parquet"):
        path = CLEAN / name
        if path.exists():
            digest.update(path.read_bytes())
    return f"clean-{max(d for d in days if d < segment('sealed')[0]):%Y%m%d}-{digest.hexdigest()[:10]}"


def build_all() -> dict:
    report: dict = {}
    for name in ("stock", "etf"):
        days = raw_days(name)
        frames = [day_frame(read_raw(name, d), name) for d in days]
        df = finish(add_adjustment(pl.concat(frames)))
        report[name] = {"days": len(days), "codes": df["code"].n_unique(), "dup": int(df.is_duplicated().sum()),
                        "adjust_events": df.filter((pl.col("step") - 1).abs() > 1e-9).height,
                        **split_write(df, name)}
        del frames, df
    days = raw_days("index")
    report["index"] = {"days": len(days), **split_write(build_index(days), "index")}
    version = data_version(raw_days("stock"))
    (CLEAN / "version.json").write_text(json.dumps({"version": version}))
    report["version"] = version
    return report


def raw_size(dataset: str) -> int:
    return sum(len(gzip.decompress(p.read_bytes())) for p in (RAW / dataset).glob("*/*.json.gz"))
