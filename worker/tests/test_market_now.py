"""시장 상태 탭: 전략 검증과 섞이지 않고, 지난 값이 나중에 바뀌지 않고, 알림은 들어간 날 한 번만 간다."""

from __future__ import annotations

import datetime as dt
import json
import re
import sys
from types import SimpleNamespace

import httpx
import numpy as np
import polars as pl
import psycopg
import pytest

from arbiter.collect import cli
from arbiter.collect.public_data import CollectError
from arbiter.market_now import collect, data, page, refresh
from arbiter.market_now import numbers as n
from arbiter.settings import REPO, load_config, pg_dsn
from tests.fake_now import ETFS, FakeConn, fake_now

CFG = load_config("market_now.yaml")


@pytest.fixture(scope="module")
def now() -> data.Now:
    return fake_now()


@pytest.fixture(scope="module")
def made(now):
    return page.build(now, FakeConn(now))


def test_nothing_that_makes_or_judges_strategies_can_reach_this_package():
    root = REPO / "worker/src/arbiter"
    users = {str(p.relative_to(root)).replace("\\", "/") for p in root.rglob("*.py")
             if re.search(r"arbiter(\.| import .*)market_now", p.read_text(encoding="utf-8")) and p.parent.name != "market_now"}
    assert users == {"collect/cli.py"}
    for path in (root / "market_now").glob("*.py"):
        assert "open_sealed(" not in path.read_text(encoding="utf-8")


def test_past_values_do_not_change_when_new_days_come(now):
    old = fake_now(cut=30)
    wide = [n.spread(x.stocks) for x in (old, now)]
    assert wide[1].filter(pl.col("date") <= old.as_of).equals(wide[0])
    moods = [n.mood(x.kospi, w.filter(pl.col("market") == "KOSPI"), x.gauges, CFG["mood"]).filter(pl.col("score").is_finite())
             for x, w in zip((old, now), wide, strict=True)]
    shared = moods[1].filter(pl.col("date") <= old.as_of)
    assert len(moods[0]) > 200 and np.allclose(moods[0]["score"], shared["score"]) and shared["score"].is_between(0, 100).all()
    states = [n.regime(x.kospi["close"].to_numpy(), CFG["regime"])["state"].to_list() for x in (old, now)]
    assert states[1][:len(states[0])] == states[0] and set(states[1][-500:]) <= set(n.STATES)


def test_state_changes_only_after_three_days_in_a_row():
    assert n._hold([None, True, False, False, True, False, False, False, True], 3) == [
        None, True, True, True, True, True, True, False, False]


def test_since_streak_and_by_state_by_hand():
    days = [dt.date(2024, 1, d) for d in (2, 3, 4, 5)]
    assert n.since(["가", "나", "나", "나"], days) == (days[1], 3)
    assert n.streak(np.array([5.0, -1, -2])) == -2 and n.streak(np.array([1.0, 0])) == 0
    line = [(d, a, 1.0) for d, a in zip(days, (1, 1.01, 1.01, 0.99), strict=True)]
    got = n.by_state(line, dict(zip(days, ("가", "가", "나", "나"), strict=True)))  # 4일의 손익은 3일의 국면에 넣는다
    assert got["가"] == (pytest.approx(1.01 ** 126 - 1), 2) and got["나"][0] == pytest.approx((0.99 / 1.01) ** 252 - 1)


def test_numbers_become_korean_text():
    assert [page.won(x) for x in (1.234e12, -4.18e10, 2e7, -2e7)] == ["+1.23조", "-418억", "0억", "0억"]
    assert [page.toward(x) for x in (48, 50, "하락·불안", "상승·안정", 41)] == ["48로", "50으로", "하락·불안으로", "상승·안정으로", "41로"]
    assert [page.band(x, CFG["mood"]) for x in (0, 24.4, 25, 50, 75.4, 76, 100)] == [
        "극단적 공포", "극단적 공포", "공포", "중립", "탐욕", "극단적 탐욕", "극단적 탐욕"]


def test_page_has_every_part_and_no_strategy_result_after_2025(now, made):
    assert made.as_of == now.as_of and made.states[0] == made.state and sorted(made.states) == sorted(n.STATES)
    assert [len(t.rows) for t in made.sectors] == [23, 21] and [r[0] for r in made.indexes] == list(CFG["indexes"])
    assert [r[1] for r in made.etfs] == list(CFG["etf"]["groups"])
    assert "가짜 레버리지" not in {r.text for r in made.etf_ranks if r.title != "거래대금"}
    assert len(made.mood_items) == 6 and abs(made.mood.score - np.mean([x.score for x in made.mood_items])) <= 1
    conn = FakeConn(now)
    for row in conn.rows:
        row[3].append(["2026-01-02", 99.0, 1.0])
    assert page.build(now, conn).strategies == made.strategies


def test_heat_map_puts_big_common_stocks_under_our_sector_names(now, made):
    names = [set(CFG["sectors"][m.market].values()) | {"기타"} for m in made.heat]
    assert [m.market for m in made.heat] == ["코스피", "코스닥"]
    assert all(set(m.sectors) <= known for m, known in zip(made.heat, names, strict=True))  # 증권사의 '전기·전자'도 우리 이름으로 모인다
    tiles = [t for m in made.heat for rows in m.sectors.values() for t in rows]
    today = now.stocks.filter(pl.col("date") == now.as_of)
    some = today.filter(pl.col("name") == tiles[0][0]).row(0, named=True)
    assert tiles[0][1] == page.won(some["mcap"])[1:] and tiles[0][2] == page.pct(some["close"] / some["base"] - 1)
    few = data.heat_stocks(now.stocks, 3)
    assert few.group_by("market").len()["len"].to_list() == [3, 3] and few["code"].str.ends_with("0").all()


def test_us_stress_has_its_own_date_and_korean_mood_ignores_it(now, made):
    (got,) = made.abroad
    assert got.as_of == now.abroad["date"].max() and [x[0] for x in got.before] == ["1주 전", "1개월 전", "1년 전"]
    assert float(got.value) == pytest.approx(got.line[-1][1], abs=0.006) and len(got.line) == n.YEAR + 1
    bare = page.build(data.Now(**{**vars(now), "abroad": now.abroad.clear(), "industries": {}}), FakeConn(now))
    assert bare.abroad == [] and bare.mood == made.mood and {k for m in bare.heat for k in m.sectors} == {"기타"}


def test_industry_is_asked_once_and_its_price_is_thrown_away(tmp_path):
    asked = []

    def get(path, tr, **ask):
        asked.append(ask["FID_INPUT_ISCD"])
        return {"output": {"bstp_kor_isnm": "" if asked[-1] == "000030" else "금융 ", "stck_prpr": "12345"}}

    kis = SimpleNamespace(get=get)
    assert collect.industries(["000010", "000020", "000030"], kis, tmp_path) == []
    assert collect.industries(["000010", "000020", "000030"], kis, tmp_path) == []
    assert asked == ["000010", "000020", "000030", "000030"]  # 이름이 비어 온 종목만 다음에 다시 묻는다
    text = (tmp_path / "industries.json").read_text(encoding="utf-8")
    assert json.loads(text) == {"000010": "금융", "000020": "금융"} and "12345" not in text


def test_stress_file_is_read_and_a_broken_one_keeps_the_old(tmp_path):
    at = lambda *d: int(dt.datetime(*d, tzinfo=dt.UTC).timestamp() * 1000)  # noqa: E731
    good = {"OFRFSI": {"data": [[at(2023, 12, 29), 1.0], [at(2026, 12, 28), -2.5], [at(2026, 12, 29), None], [at(2026, 12, 30), -2.377]]}}
    answer = lambda body: httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=body)))  # noqa: E731
    assert collect.stress(tmp_path, answer(good)) == 2
    kept = pl.read_parquet(tmp_path / "abroad.parquet").rows()
    assert kept == [(dt.date(2026, 12, 28), "stress", -2.5), (dt.date(2026, 12, 30), "stress", -2.377)]
    for bad in ({}, {"OFRFSI": {"data": []}}, {"OFRFSI": {"data": [["x", 1]]}}):
        with pytest.raises(CollectError):
            collect.stress(tmp_path, answer(bad))
    assert pl.read_parquet(tmp_path / "abroad.parquet").rows() == kept


def test_flows_wait_until_every_index_has_come(now, made):
    flows = page.build_flows(now, made)
    assert set(flows.sectors["코스피"]) == {r[0] for r in made.sectors[0].rows} and len(flows.etfs) == len(ETFS) - 1
    assert "기각" in flows.trend_note and all(len(x) == 4 for x in flows.sectors["코스닥"].values())
    late = now.index_flows.filter((pl.col("code") != "2001") | (pl.col("date") < now.as_of))
    assert page.build_flows(data.Now(**{**vars(now), "index_flows": late}), made) is None


def test_flows_come_in_won_and_later_answers_replace_earlier_ones(tmp_path):
    row = {"stck_bsop_date": "20260105", "frgn_ntby_tr_pbmn": "120", "orgn_ntby_tr_pbmn": "-20", "prsn_ntby_tr_pbmn": "-100"}
    old = row | {"stck_bsop_date": "20251230"}
    kis = SimpleNamespace(get=lambda path, tr, **ask: {"output": [row, old], "output2": [row, old]})
    first = dt.date(2026, 1, 1)
    got = collect.index_flow(kis, "0001", "KSP", dt.date(2026, 1, 5), first)
    assert got.rows() == [(dt.date(2026, 1, 5), "0001", 1.2e8, -2e7, -1e8)]  # 2025년 것은 버린다
    path = tmp_path / "flows.parquet"
    collect.merge(path, [got])
    assert collect.merge(path, [got.with_columns(person=pl.lit(5.0))]) == 1 and pl.read_parquet(path)["person"][0] == 5.0


def test_one_broken_answer_does_not_stop_the_rest(tmp_path, monkeypatch):
    row = {"stck_bsop_date": "20260105", "frgn_ntby_tr_pbmn": "1", "orgn_ntby_tr_pbmn": "1", "prsn_ntby_tr_pbmn": "-2"}

    def get(path, tr, **ask):
        if ask["FID_INPUT_ISCD"] == "0013":
            raise CollectError("HTTP 500")
        return {"output": [row], "output2": [row]}

    failed = collect.run(dt.date(2026, 1, 5), ["069500"], SimpleNamespace(get=get, calls=0), tmp_path, log=lambda m: None)
    assert len(failed) == 1 and "HTTP 500" in failed[0]
    assert pl.read_parquet(tmp_path / "index_flows.parquet")["code"].n_unique() == 46
    assert pl.read_parquet(tmp_path / "etf_flows.parquet")["code"].to_list() == ["069500"]
    asked = []
    kis = SimpleNamespace(get=lambda path, tr, **ask: asked.append(ask["FID_INPUT_ISCD"]) or {"output": [row]}, calls=1)
    assert collect.run(dt.date(2026, 1, 5), ["069500"], kis, tmp_path, log=lambda m: None, again=False) == []
    assert asked == ["0013"]  # 못 받은 것만 다시 받는다


def test_a_dead_broker_is_not_asked_hundreds_of_times(tmp_path):
    asked = []

    def get(path, tr, **ask):
        asked.append(ask)
        raise CollectError("접근토큰을 받지 못했습니다")

    failed = collect.run(dt.date(2026, 1, 5), [f"{k:06d}" for k in range(300)], SimpleNamespace(get=get, calls=0), tmp_path)
    assert len(asked) == len(failed) == 2 * collect.GIVE_UP and not list(tmp_path.iterdir())


def before(state: str, text: str) -> dict:
    return {"state": state, "mood": {"text": text}}


def test_news_only_on_the_day_something_starts(made):
    extreme = made.model_copy(update={"state": "하락·불안", "mood": made.mood.model_copy(update={"score": 12, "text": "극단적 공포"})})
    assert refresh.is_news(before("상승·불안", "극단적 공포"), extreme) and refresh.is_news(before("하락·불안", "공포"), extreme)
    assert not refresh.is_news(before("하락·불안", "극단적 공포"), extreme)
    calm = extreme.model_copy(update={"mood": made.mood.model_copy(update={"score": 30, "text": "공포"})})
    assert not refresh.is_news(before("하락·불안", "극단적 공포"), calm)  # 극단에서 나온 날은 알리지 않는다


@pytest.mark.db
@pytest.mark.xdist_group("db")
def test_refresh_stores_the_page_and_tells_once(now, monkeypatch):
    monkeypatch.setenv("ARBITER_DB", "arbiter_test")
    try:
        owner = psycopg.connect(pg_dsn("arbiter_owner", "arbiter_test"), autocommit=True, connect_timeout=2)
        owner.execute("DELETE FROM market_pages WHERE as_of < '2026-01-01'")
    except psycopg.Error:
        pytest.skip("arbiter_test가 준비되지 않았다. ops/web.ps1 test를 먼저 돌린다")
    days, told, asked = {"now": fake_now(cut=1)}, [], []
    monkeypatch.setattr(data, "last_day", lambda: days["now"].as_of)
    monkeypatch.setattr(data, "load", lambda day: days["now"])
    monkeypatch.setattr(collect, "gauges", lambda day: asked.append(day))
    monkeypatch.setattr(collect, "run", lambda *a, **k: [])
    monkeypatch.setattr(collect, "stress", lambda: 0)
    monkeypatch.setattr(collect, "industries", lambda codes, kis: [])
    run = lambda **k: refresh.refresh(lambda m: None, tell=lambda conn, text, changed: told.append((text, changed)), **k)  # noqa: E731
    assert run() == [] and told == []  # 견줄 날이 없으면 알리지 않는다
    owner.execute("UPDATE market_pages SET page = jsonb_set(page, '{state}', '\"다른 국면\"') WHERE as_of = %s", (days["now"].as_of,))
    days["now"] = now
    assert run(again=False) == [] and len(told) == 1 and "이전 다른 국면" in told[0][0] and told[0][1]
    assert run(again=False) == [] and len(asked) == 2  # 이미 만든 날이면 아무것도 받지 않는다
    assert run() == [] and len(asked) == 3 and len(told) == 1  # 손으로 다시 만들어도 또 알리지 않는다
    assert owner.execute("SELECT count(*), bool_and(flows IS NOT NULL) FROM market_pages WHERE as_of < '2026-01-01'").fetchone() == (2, True)
    owner.execute("DELETE FROM market_pages WHERE as_of < '2026-01-01'")
    owner.close()


def test_a_collection_that_dies_is_told_and_the_market_page_is_still_made(monkeypatch):
    told, made_pages = [], []

    def dies():
        raise OSError("디스크가 가득 찼다")

    monkeypatch.setattr("arbiter.collect.daily.run_daily", dies)
    monkeypatch.setattr("arbiter.notify.notify", told.append)
    monkeypatch.setattr("arbiter.beats.beat", lambda *a, **k: True)
    monkeypatch.setattr("arbiter.market_now.refresh.refresh", lambda log, again: made_pages.append(again) or ["코스피 수급: HTTP 500"])
    monkeypatch.setattr(sys, "argv", ["arbiter-collect", "daily"])
    assert cli.main() == 1 and made_pages == [False]
    assert "수집이 멈췄습니다" in told[0] and "디스크가 가득 찼다" in told[0] and "코스피 수급: HTTP 500" in told[1]
