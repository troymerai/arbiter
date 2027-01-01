"""탐색 에이전트. 2022년 이후를 못 보는지, 시도가 빠짐없이 남는지, 사용자 일감에 비켜 주는지."""

from __future__ import annotations

import datetime as dt
import random

import polars as pl
import psycopg
import pytest

from arbiter.agents.backtester import SegmentBacktester
from arbiter.agents.explorer import tell
from arbiter.agents.rule_shapes import Idea
from arbiter.jobs import explore
from arbiter.jobs.explore import Explorer
from arbiter.jobs.trials import TrialLedger
from arbiter.market.store import Market, load_dev
from arbiter.settings import pg_dsn
from tests.fake_llm import FakeLLM
from tests.test_jobs import example, owner, submit, web  # noqa: F401

LAST = dt.date(2021, 12, 31)
DB = [pytest.mark.db, pytest.mark.xdist_group("db")]


def early(market: Market) -> Market:
    return Market(market.prices.filter(pl.col("date") <= LAST), market.riskfree, "synthetic+dev")


def idea(**kw) -> dict:
    """부를 때마다 지문이 다른 규칙."""
    by = {"kind": "return", "n": 20, "skip": 0}
    keep = [{"left": {"kind": "close", "n": None, "skip": 0}, "op": ">", "right": random.random()}]
    return {"name": "시험 규칙", "reason": "사람들이 좋은 소식에 늦게 반응하기 때문이다.",
            "universe": {"kind": "kr_stock_top_cap", "count": 40},
            "rule": {"type": "rank", "by": by, "order": "high", "top_n": 5, "rebalance": "monthly", "filters": keep}} | kw


def test_exploration_data_ends_with_2021(tmp_path, random_market):
    random_market.prices.write_parquet(tmp_path / "stock.parquet")
    days = pl.DataFrame({"date": [dt.date(2020, 1, 2), dt.date(2022, 1, 3)]})
    days.with_columns(rate=0.01).write_parquet(tmp_path / "cd91.parquet")
    days.with_columns(index=pl.lit("KOSPI"), close=1.0).write_parquet(tmp_path / "index.parquet")
    days.rename({"date": "known"}).write_parquet(tmp_path / "fundamentals.parquet")
    (tmp_path / "version.json").write_text('{"version": "v"}')
    got = load_dev("stock", tmp_path)
    assert random_market.prices["date"].max() > LAST >= got.prices["date"].max()
    assert [f.height for f in (got.riskfree, got.index, got.facts)] == [1, 1, 1] and got.version == "v+dev"


def test_reading_past_2021_while_exploring_is_refused(random_market):
    with pytest.raises(PermissionError, match="탐색 구간까지만"):
        SegmentBacktester(random_market, "dev")
    assert SegmentBacktester(early(random_market), "dev").end == LAST


@pytest.mark.parametrize("change", [
    {"rule": {"type": "rank", "by": {"kind": "breadth", "n": 5}, "order": "high", "top_n": 5, "rebalance": "monthly"}},
    {"universe": {"kind": "kr_etf", "count": 100},
     "rule": {"type": "rank", "by": {"kind": "roe"}, "order": "high", "top_n": 5, "rebalance": "monthly"}}])
def test_rules_that_mean_nothing_are_sent_back(change):
    with pytest.raises(ValueError):
        Idea.model_validate(idea(**change))


@pytest.mark.parametrize("kind, n, op, right, fine", [
    ("trading_value", 20, ">", 0, False), ("trading_value", 20, ">", 1e10, True), ("flow_osc", 20, ">", 0, True),
    ("sector_strength", 60, ">=", 0.7, False), ("sector_strength", 60, ">=", 70, True), ("sector_strength", 60, "<=", 0, True),
    ("supply_level", 78, "<=", 100, False), ("supply_level", 78, ">=", 100, True), ("supply_level", 78, ">", 100, False),
    ("foreign_days", 5, ">=", 5, True), ("foreign_days", 5, ">", 5, False), ("foreign_days", 5, ">=", 0, False),
    ("return", 20, "<", -0.1, True), ("close", None, ">", -1, False)])
def test_conditions_that_pick_nothing_are_sent_back(kind, n, op, right, fine):
    """탐색 에이전트가 "거래대금 강도가 양수"를 "평균 거래대금이 0보다 크다"로 옮겨, 늘 맞는 조건으로 시도 하나를 버렸다."""
    rule = {"type": "event", "hold_days": 20, "entry": [{"left": {"kind": kind, "n": n}, "op": op, "right": right}]}
    if fine:
        Idea.model_validate(idea(rule=rule))
    else:
        with pytest.raises(ValueError):
            Idea.model_validate(idea(rule=rule))


@pytest.fixture
def explorer(owner, random_market, monkeypatch):  # noqa: F811
    try:
        owner.execute("SELECT 1 FROM explore_log LIMIT 1")
    except psycopg.Error:
        pytest.skip("arbiter_test에 새 표가 없다. ops/web.ps1 test를 먼저 돌린다")
    with TrialLedger(pg_dsn(db="arbiter_test")) as ledger:
        yield Explorer(ledger, lambda kind: early(random_market), lambda kind: random_market)


def counts(conn, table: str, rule: str) -> int:
    return conn.execute(f"SELECT count(*) FROM {table} WHERE rule_hash = %s", (rule,)).fetchone()[0]


@pytest.mark.db
@pytest.mark.xdist_group("db")
def test_every_try_is_written_down_and_confirm_numbers_stay_hidden(explorer, tmp_path, monkeypatch):
    monkeypatch.setitem(explorer.cfg, "min_dev_trades", 1)
    conn, seen = explorer.conn, []
    for _ in range(12):  # 탐색 구간을 넘어 확인 구간까지 간 것이 나올 때까지
        llm = FakeLLM(explore=idea(rule=idea()["rule"] | {"top_n": random.randint(2, 30), "order": random.choice(["high", "low"])}))
        outcome, spec = explorer.try_one(llm, "explore-test")
        seen.append(outcome)
        rule = spec.rule_hash()
        assert counts(conn, "explore_log", rule) == 1
        assert counts(conn, "trial_ledger", rule) == (1 if outcome == "dev_fail" else 2)
        if outcome != "dev_fail":
            break
    assert explorer.try_one(llm, "explore-test")[0] == "repeat"  # 같은 규칙은 다시 돌리지 않는다
    assert counts(conn, "trial_ledger", rule) == (1 if outcome == "dev_fail" else 2)
    last = explorer.view()["tries"][-1]
    assert set(last) == {"rule", "dev", "outcome", "failed"} and all(isinstance(g, str) for g in last["failed"] or [])
    text = tell({"tries": [last], "families": {}})
    assert "탐색 구간(2020~2021)" in text
    assert not any(str(y) in text for y in (2022, 2023, 2024, 2025))


def test_confirm_numbers_cannot_pass_as_exploration_numbers(random_market):
    result = SegmentBacktester(random_market).evaluate(explore.make_spec(Idea.model_validate(idea())), 1)
    with pytest.raises(ValueError, match="탐색 구간"):
        explore.dev_numbers(result)


@pytest.mark.db
@pytest.mark.xdist_group("db")
def test_explorer_counts_everything_it_looked_at(explorer):
    spec = explore.make_spec(Idea.model_validate(idea()))
    before = explorer.ledger.count_with(spec, "confirm")
    other = explore.make_spec(Idea.model_validate(idea(rule=idea()["rule"] | {"by": {"kind": "volatility", "n": 60}, "order": "low"})))
    assert other.family != spec.family
    result = explorer.run_one("confirm", other)
    explorer.write("explore-test", Idea.model_validate(idea()), other, "confirm_fail", explore.dev_numbers(explorer.run_one("dev", other)), ["after_cost"])
    assert explorer.ledger.count_with(spec, "confirm") == before + 1  # 계열이 달라도 센다
    human = spec.model_copy(update={"source": "human"})
    assert explorer.ledger.count_with(human, "confirm") <= before and result.segment == "confirm"


@pytest.mark.db
@pytest.mark.xdist_group("db")
def test_explorer_steps_aside_for_members(explorer, web, owner):  # noqa: F811
    owner.execute("UPDATE drafts SET status = 'failed' WHERE status IN ('queued', 'running')")
    assert not explore.someone_waits(explorer.conn)
    submit(web, example("momentum"))
    assert explore.someone_waits(explorer.conn)


@pytest.mark.db
@pytest.mark.xdist_group("db")
def test_exploration_log_cannot_be_changed(explorer, owner):  # noqa: F811
    for sql in ("DELETE FROM explore_log", "UPDATE explore_log SET name = 'x'"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            owner.execute(sql)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            explorer.conn.execute(sql)


@pytest.mark.db
@pytest.mark.xdist_group("db")
def test_exploration_stops_when_the_quarter_is_full(explorer, monkeypatch):
    conn = explorer.conn
    before, spec = explore.found_this_quarter(conn), explore.make_spec(Idea.model_validate(idea()))
    add = ("INSERT INTO explore_log (run_id, name, reason, rule_hash, family, spec, outcome) "
           "VALUES ('t', 't', 't', 'quarter', 'x', %s, 'candidate')")
    with conn.transaction(force_rollback=True):
        conn.execute(add, (spec.model_dump_json(),))
        assert explore.found_this_quarter(conn) == before + 1
    monkeypatch.setenv("ARBITER_DB", "arbiter_test")
    monkeypatch.setattr(explore, "unreported", lambda conn: [])
    monkeypatch.setattr(explore, "found_this_quarter", lambda conn: explorer.cfg["per_quarter"])
    monkeypatch.setattr(explore, "beat", lambda *a, **k: True)
    monkeypatch.setattr("arbiter.llm.server.running", lambda: pytest.fail("모델을 켜면 안 된다"))
    assert explore.explore_forever(12) == {}


def test_a_weekly_run_that_dies_is_told(monkeypatch):
    from arbiter.jobs import cli

    told, beats = [], []

    def dies(ideas, hours):
        raise RuntimeError("모델 서버가 꺼졌습니다")

    monkeypatch.setattr(explore, "explore_forever", dies)
    monkeypatch.setattr("arbiter.notify.notify", told.append)
    monkeypatch.setattr("arbiter.beats.beat", lambda name, note, ok: beats.append((name, ok)))
    assert cli._explore(None, 3) == 1 and "모델 서버가 꺼졌습니다" in told[0] and beats == [("explore", False)]
