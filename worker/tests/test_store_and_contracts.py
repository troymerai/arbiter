from __future__ import annotations

import datetime as dt
import json

import jsonschema
import polars as pl
import pytest
from pydantic import ValidationError

from arbiter.contracts import CONTRACTS, StrategySpec, render_schemas
from arbiter.market.clean import split_write
from arbiter.market.store import SealError, load_clean, open_sealed
from arbiter.settings import REPO

from .specs import BREAKOUT, spec


@pytest.fixture
def folders(tmp_path, random_market):
    clean, sealed = tmp_path / "clean", tmp_path / "sealed"
    shifted = random_market.prices.with_columns(pl.col("date").dt.offset_by("6mo"))
    split_write(shifted, "stock", clean, sealed)
    split_write(pl.DataFrame({"date": [dt.date(2020, 1, 1), dt.date(2026, 1, 5)], "rate": [0.03, 0.03]}), "cd91", clean,
                sealed)
    (clean / "version.json").write_text(json.dumps({"version": "v"}))
    return dict(clean=clean, sealed=sealed, ledger=tmp_path / "ledger")


def test_clean_folder_has_no_sealed_day(folders):
    market = load_clean(folder=folders["clean"])
    assert market.prices["date"].max() < dt.date(2026, 1, 1) and market.riskfree["date"].max() < dt.date(2026, 1, 1)
    assert pl.read_parquet(folders["sealed"] / "stock.parquet")["date"].min() >= dt.date(2026, 1, 1)


@pytest.mark.parametrize("stage", ["design", "blind_rebuttal", "backtest", "informed_rebuttal", "explore", ""])
def test_only_the_verdict_stage_opens_the_seal(folders, stage):
    with pytest.raises(SealError):
        open_sealed("abc", stage=stage, **folders)
    assert not folders["ledger"].exists()


def test_seal_opens_once_per_rule(folders):
    assert open_sealed("abc", stage="verdict", **folders).prices["date"].max() >= dt.date(2026, 1, 1)
    with pytest.raises(SealError):
        open_sealed("abc", stage="verdict", **folders)
    open_sealed("other", stage="verdict", **folders)


def test_schema_files_match_the_code():
    for name, text in render_schemas().items():
        saved = (REPO / "contracts" / "schemas" / f"{name}.v1.json").read_text(encoding="utf-8")
        assert saved == text, f"{name}: python -m arbiter.contracts 로 다시 만드세요"


def test_examples_match_the_schemas():
    schemas = {k: json.loads(v) for k, v in render_schemas().items()}
    files = sorted((REPO / "contracts" / "examples").glob("*.json"))
    assert len(files) >= 7
    for path in files:
        name = next(n for n in CONTRACTS if path.name.startswith(n))
        data = json.loads(path.read_text(encoding="utf-8"))
        jsonschema.validate(data, schemas[name], format_checker=jsonschema.FormatChecker())
        CONTRACTS[name].model_validate(data)


def test_same_rule_has_same_hash_whatever_the_name():
    a, b = spec(BREAKOUT, "하나"), spec(BREAKOUT, "둘")
    assert a.rule_hash() == b.rule_hash()
    assert spec(BREAKOUT, count=31).rule_hash() != a.rule_hash()


@pytest.mark.parametrize("change", [
    {"rule": {"type": "event", "entry": [{"left": {"kind": "rsi", "n": 14}, "op": "<", "right": 30}], "hold_days": 5}},
    {"rule": {"type": "event", "entry": [{"left": {"kind": "close"}, "op": ">", "right": 1}]}},
    {"execution": "same_close"},
])
def test_unknown_conditions_are_refused(change):
    with pytest.raises(ValidationError):
        StrategySpec.model_validate(spec(BREAKOUT).model_dump(mode="json") | change)
