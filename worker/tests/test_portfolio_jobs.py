"""모의 포트폴리오를 모으고 글자로 바꾸고 저장하는 일, 그리고 분기 재심사."""

from __future__ import annotations

import datetime as dt
import json
import os
import random
from dataclasses import replace

import numpy as np
import polars as pl
import psycopg
import pytest

from arbiter.agents.graph import VERDICT_KO
from arbiter.contracts import StrategySpec, VerdictReport
from arbiter.engine.costs import Costs
from arbiter.engine.evaluate import _bounds
from arbiter.engine.panel import build_panel
from arbiter.engine.simulate import simulate
from arbiter.jobs import portfolio, review
from arbiter.jobs.portfolio import Judged, build
from arbiter.market.store import Market, SealError
from arbiter.settings import REPO, pg_dsn

EXAMPLES = REPO / "contracts/examples"
START, END = dt.date(2025, 1, 1), dt.date(2025, 12, 31)


def judged(sid: int, name: str, verdict: str, shared: bool = True, joins: bool = False, draft: bool = False,
           first: dt.date = dt.date(2024, 6, 3), **rule) -> Judged:
    raw = json.loads((EXAMPLES / f"strategy-spec.{name}.json").read_text(encoding="utf-8"))
    spec = StrategySpec.model_validate(raw | {"universe": {"count": 30}, "rule": raw["rule"] | rule})
    report = json.loads((EXAMPLES / "verdict-report.fake.json").read_text(encoding="utf-8"))
    return Judged(sid, f"전략{sid}", shared, joins, verdict, draft, first, first, spec,
                  report | {"spec": spec.model_dump(mode="json"), "verdict": verdict}, -0.9)


@pytest.fixture(scope="module")
def made(random_market):
    """종목 40개짜리 가짜 시세로 2025년을 다시 돌린다."""
    days = random_market.prices["date"].unique().sort()
    index = pl.DataFrame({"date": days, "close": 100 * np.cumprod(1 + np.random.default_rng(1).normal(0.0003, 0.01, len(days)))})

    def go(*items: Judged, market: Market = random_market):
        return build(list(items), START, END, "replay", "연습", load=lambda kind: market, index_of=lambda name: index)

    go.index = index
    return go


def test_without_a_passed_strategy_everything_is_the_index(made):
    page, tracks = made(judged(1, "momentum", "hold"), judged(2, "lowvol", "reject"),
                        judged(3, "momentum", "pass", draft=True, top_n=7))
    assert [h.title for h in page.holdings] == ["코스피 지수"] and page.holdings[0].mark == "100.0%" and not page.changes
    line = made.index.filter(pl.col("date") <= END)["close"]
    base = made.index.filter(pl.col("date") < START)["close"][-1]
    assert page.metrics[0][1] == page.metrics[0][2] == f"{(line[-1] / base - 1) * 100:.1f}%"
    assert {t.verdict_text for t in page.tracked} == {"판단 보류", "기각", "통과 (최종 검증 전)"} and set(tracks) == {1, 2, 3}


def test_track_numbers_are_the_engine_numbers(made, random_market):
    j = judged(1, "momentum", "reject")
    _, tracks = made(j)
    panel = build_panel(random_market, j.spec.universe, END)
    run = simulate(panel, j.spec.rule, Costs.load(), *_bounds(panel, START, END))
    page = tracks[1]
    assert page.metrics[0][1] == f"{(run.equity[-1] - 1) * 100:.1f}%" and page.equity[-1][1] == round(run.equity[-1], 5)
    amount = run.shares * np.nan_to_num(panel.close[-1])
    assert len(page.holdings) == int((amount > 0).sum())
    assert page.holdings[0].weight == f"{amount.max() / run.equity[-1] * 100:.1f}%"
    months = np.prod([1 + float(m[1].rstrip("%")) / 100 for m in page.months])
    assert months == pytest.approx(run.equity[-1], abs=0.01)  # 달마다의 수익을 이으면 한 해 수익이다
    assert page.next_review == dt.date(2026, 1, 1)


def test_passed_strategies_join_and_members_stay_nameless(made):
    mine = judged(4, "lowvol", "pass", shared=False, joins=True)
    page, _ = made(judged(1, "momentum", "pass"), mine, judged(5, "momentum", "pass", shared=False, joins=False, top_n=9))
    text = page.model_dump_json()
    assert {h.title for h in page.holdings} == {"코스피 지수", "전략1", "회원 전략"} and "전략4" not in text and "전략5" not in text
    assert sum(float(h.mark.rstrip("%")) for h in page.holdings) == pytest.approx(100, abs=0.2)
    assert sum(float(p[3].rstrip("%")) for p in page.parts) == pytest.approx(100, abs=0.3)


def test_same_rule_from_two_people_counts_once(made):
    one, _ = made(judged(1, "momentum", "pass"))
    two, _ = made(judged(1, "momentum", "pass"), judged(2, "momentum", "pass", shared=False, joins=True))
    assert one.equity == two.equity and one.holdings == two.holdings


def test_few_member_strategies_are_left_out_of_the_groups(made):
    names = lambda *items: made(*items)[0].columns  # noqa: E731
    members = [judged(i, "momentum", "reject", shared=False, top_n=i) for i in (5, 6, 7)]
    assert "기각 전략 평균" not in names(*members[:2]) and "기각 전략 평균" in names(*members)


def test_running_twice_gives_the_same_page_and_later_days_do_not_change_it(made, random_market):
    items = judged(1, "momentum", "pass"), judged(2, "lowvol", "reject")
    page, tracks = made(*items)
    assert made(*items) == (page, tracks)
    early = Market(random_market.prices.filter(pl.col("date") <= dt.date(2025, 6, 30)), random_market.riskfree, "synthetic")
    half, _ = made(*items, market=early)
    assert page.equity[:len(half.equity)] == half.equity


def test_live_tracking_stays_shut_until_the_user_decides(made, random_market, monkeypatch):
    with pytest.raises(SealError):
        portfolio.live(None)
    monkeypatch.setattr(portfolio, "judged_strategies", lambda conn: [judged(1, "momentum", "hold")])
    monkeypatch.setitem(portfolio.load_config("portfolio.yaml"), "live_from", "2025-03-01")
    page, tracks = portfolio.live(None, lambda kind: random_market, lambda name: made.index)
    assert page.kind == "live" and page.started >= dt.date(2025, 3, 1) and page.as_of == random_market.prices["date"].max()


# ---- 분기 재심사


class Ledger:
    def __init__(self):
        self.rows = []

    def count_with(self, spec, segment):
        return 2

    def count_reviews(self, family):
        return len(self.rows)

    def record(self, spec, result):
        self.rows.append(result)


def test_review_days():
    months = [1, 4, 7, 10]
    assert review.quarter_start(dt.date(2027, 3, 31), months) == dt.date(2027, 1, 1)
    assert review.quarter_start(dt.date(2027, 4, 1), months) == dt.date(2027, 4, 1)
    old, new = judged(1, "momentum", "hold"), judged(2, "momentum", "hold", first=dt.date(2027, 4, 5))
    assert review.due([old, new], dt.date(2027, 4, 9)) == [old]


@pytest.mark.parametrize("was, counted", [("hold", 1), ("pass", 0)])
def test_only_strategies_that_did_not_pass_add_a_trial(random_market, was, counted):
    ledger = Ledger()
    out = review.review_one(judged(1, "momentum", was), random_market, END, ledger)
    report = VerdictReport.model_validate(out["report"])
    assert len(ledger.rows) == counted and report.trial_count == 2 + counted
    assert report.report_id.endswith("-review-20251231") and report.headline.startswith("다시 심사했다")
    assert VERDICT_KO[report.verdict] in report.headline and "2025-" in report.reasons[0]


def test_passing_every_gate_is_not_enough_within_a_year(random_market, monkeypatch):
    monkeypatch.setattr(review, "decide", lambda gates: "pass")
    monkeypatch.setattr(review, "fresh_excess", lambda j, m, e: (364, 0.2))
    j = judged(1, "momentum", "hold")
    early = review.review_one(j, random_market, END, Ledger())["report"]
    assert early["verdict"] == "hold" and any("1년 넘게" in r for r in early["reasons"])
    monkeypatch.setattr(review, "fresh_excess", lambda j, m, e: (365, 0.2))
    assert review.review_one(j, random_market, END, Ledger())["report"]["verdict"] == "pass"
    monkeypatch.setattr(review, "fresh_excess", lambda j, m, e: (700, -0.01))
    assert review.review_one(j, random_market, END, Ledger())["report"]["verdict"] == "hold"


def test_agents_argue_again_only_when_the_verdict_changes(random_market, monkeypatch):
    called = []
    j = judged(1, "momentum", "pass")

    def argue(j, tester, trials):
        called.append(trials)
        return {"report": j.report | {"verdict": "pass"}, "checks": {}}

    monkeypatch.setattr(review, "decide", lambda gates: "pass")
    review.review_one(j, random_market, END, Ledger(), argue)
    assert not called
    monkeypatch.setattr(review, "decide", lambda gates: "reject")
    out = review.review_one(j, random_market, END, Ledger(), argue)
    assert called == [2] and out["report"]["verdict"] == "reject"  # 에이전트가 통과라고 해도 올라가지 않는다


def test_fresh_excess_uses_only_days_after_the_first_verdict(random_market):
    j = judged(1, "momentum", "hold", first=dt.date(2025, 6, 30))
    days, gap = review.fresh_excess(j, random_market, END)
    panel = build_panel(random_market, j.spec.universe, END)
    first, last = _bounds(panel, dt.date(2025, 7, 1), END)
    mine, bench = (simulate(panel, r, Costs.load(), first, last).equity[-1] for r in (j.spec.rule, None))
    assert days == (panel.dates[-1] - dt.date(2025, 6, 30)).days and gap == pytest.approx(mine - bench)
    assert review.fresh_excess(replace(j, first_on=dt.date(2025, 12, 31)), random_market, END) == (0, 0.0)


# ---- 저장


@pytest.mark.db
@pytest.mark.xdist_group("db")
def test_seed_and_store_can_run_twice(made, tmp_path, random_market):
    from arbiter.jobs.portfolio_cli import seed

    try:
        conn = psycopg.connect(pg_dsn(db="arbiter_test"), autocommit=True, connect_timeout=2)
        conn.execute("SELECT 1 FROM portfolio_pages LIMIT 1")
    except psycopg.Error:
        pytest.skip("arbiter_test가 준비되지 않았다. ops/web.ps1 test를 먼저 돌린다")
    with conn:
        j = judged(1, "momentum", "reject", filters=[{"left": {"kind": "close"}, "op": ">", "right": random.random()}])  # 시험 DB에 없던 규칙
        name = f"vr-test-{j.spec.rule_hash()}"
        numbers = json.loads((EXAMPLES / "backtest-result.fake.json").read_text(encoding="utf-8"))
        for stem, report in ((f"{name}-z", j.report | {"report_id": f"{name}-z", "verdict": "hold"}),  # 먼저 만든 것
                             (name, j.report | {"report_id": name})):
            for suffix, data in ((".json", report), (".page.json", {}), (".result.json", numbers)):
                (tmp_path / f"{stem}{suffix}").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.utime(tmp_path / f"{name}-z.page.json", (1, 1))
        assert seed(conn, tmp_path) == [f"{j.spec.name}: reject"] and seed(conn, tmp_path) == []  # 이름 순서가 아니라 시간 순서다
        for left in tmp_path.glob("*-z.*"):
            left.unlink()
        for suffix in (".json", ".page.json", ".result.json"):  # 회원이 웹에서 맡긴 것은 올리지 않는다
            (tmp_path / f"{name}{suffix}").rename(tmp_path / f"vr-q7{suffix}")
        assert seed(conn, tmp_path) == []
        found = [x for x in portfolio.judged_strategies(conn) if x.spec.rule_hash() == j.spec.rule_hash()]
        assert len(found) == 1 and found[0].shared and found[0].verdict == "reject" and not found[0].spans
        page, tracks = made(found[0])
        for _ in range(2):
            portfolio.store(conn, page, tracks)
        rows = conn.execute("SELECT count(*) FROM track_pages WHERE strategy_id = %s", (found[0].strategy_id,)).fetchone()
        assert rows == (1,)
        review.record(conn, found[0], review.review_one(found[0], random_market, END, Ledger()))
        assert len([x for x in portfolio.judged_strategies(conn) if x.strategy_id == found[0].strategy_id]) == 1
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("INSERT INTO strategies (owner_id, name, family, version, spec) VALUES (1, 'x', 'xx', 1, '{}')")
