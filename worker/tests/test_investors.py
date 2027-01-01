"""외국인과 기관의 수급: 받기, 표로 만들기, 규칙에 쓰는 값."""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import replace

import httpx
import numpy as np
import polars as pl
import pytest

from arbiter.agents.rule_shapes import Idea
from arbiter.collect import kis
from arbiter.collect.public_data import CollectError
from arbiter.contracts import INVESTOR, Condition, EventRule, Factor, StrategySpec, Universe
from arbiter.engine import oscillators as osc
from arbiter.engine.evaluate import evaluate
from arbiter.engine.panel import build_panel
from arbiter.family import family_of
from arbiter.market import investors
from arbiter.rule_text import describe
from arbiter.settings import REPO

from .conftest import business_days, make_market
from .specs import CLOSE, spec

D = dt.date


def row(day: dt.date, foreign: int = 3, institution: int = -1) -> dict:
    left = -(foreign + institution)
    return {"stck_bsop_date": f"{day:%Y%m%d}", "acml_tr_pbmn": "100000", "frgn_ntby_tr_pbmn": str(foreign),
            "orgn_ntby_tr_pbmn": str(institution), "frgn_ntby_qty": str(foreign), "orgn_ntby_qty": str(institution),
            "prsn_ntby_qty": str(left), "etc_ntby_qty": "0"}


def server(days: list[dt.date], refuse: int = 0):
    """물어본 날부터 거꾸로 30일을 주는 가짜 서버. 처음 refuse번은 너무 빠르다고 돌려보낸다."""
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("tokenP"):
            return httpx.Response(200, json={"access_token": "T" * 40})
        if len(seen) <= refuse + 1:
            return httpx.Response(500, json={"rt_cd": "1", "msg_cd": "EGW00201", "msg1": "초당 거래건수를 초과하였습니다."})
        if request.url.path.endswith("search-stock-info"):
            return httpx.Response(200, json={"rt_cd": "0", "output": {
                "prdt_abrv_name": "가나전자", "std_idst_clsf_cd": "032604", "std_idst_clsf_cd_name": "통신 장비", "thdt_clpr": "777"}})
        ask = request.url.params["FID_INPUT_DATE_1"]
        rows = [row(d) for d in reversed(days) if f"{d:%Y%m%d}" <= ask][:30]
        return httpx.Response(200, json={"rt_cd": "0", "output1": {"stck_prpr": "888"}, "output2": rows})

    return kis.Kis(httpx.MockTransport(answer), sleep=lambda s: None), seen


def test_every_day_is_collected_and_a_second_run_asks_nothing(tmp_path):
    days = business_days(D(2025, 8, 1), 108)  # 12월 30일까지
    client, seen = server(days, refuse=3)
    out = kis.run({"A00000": (days[0], days[-1])}, client, tmp_path, log=lambda m: None)
    table = pl.read_parquet(tmp_path / "flows" / "A00000.parquet")
    assert out["failed"] == [] and table["stck_bsop_date"].to_list() == [f"{d:%Y%m%d}" for d in days]
    assert client.refused == 3
    assert "777" not in (tmp_path / "stocks.json").read_text(encoding="utf-8")  # 지금 시세는 남기지 않는다
    asked = len(seen)
    kis.run({"A00000": (days[0], days[-1])}, client, tmp_path, log=lambda m: None)
    assert len(seen) == asked


def test_sealed_days_are_neither_asked_nor_kept(tmp_path):
    days = business_days(D(2025, 12, 1), 40)  # 2026년 1월까지 있는 서버
    client, seen = server(days)
    with pytest.raises(kis.NotAllowed):
        kis.flows(client, "A00000", D(2025, 12, 1), D(2026, 1, 5))
    assert not seen
    table = kis.flows(client, "A00000", D(2025, 12, 1), D(2025, 12, 31))
    assert table["stck_bsop_date"].max() <= "20251231"


def test_only_quote_addresses_can_be_called():
    """실전 계좌의 키이므로 주문과 잔고 주소는 설정에 적혀 있어도 부르지 않는다."""
    client, seen = server([])
    for path in ("/uapi/domestic-stock/v1/trading/order-cash", "/uapi/domestic-stock/v1/quotations/../trading/order-cash", ""):
        client.cfg = client.cfg | {"paths": {"x": path}}
        with pytest.raises(kis.NotAllowed):
            client.get("x", "TTTC0802U")
    assert not seen


def test_keys_do_not_show_up_in_errors(monkeypatch):
    monkeypatch.setattr(kis, "secret", lambda name: "K" * 36)
    broken = httpx.MockTransport(lambda r: httpx.Response(200, json={"access_token": "T" * 40}) if r.method == "POST"
                                 else (_ for _ in ()).throw(httpx.ConnectError(f"{r.url} {r.headers}")))
    with pytest.raises(CollectError) as caught:
        kis.Kis(broken, sleep=lambda s: None).get("investor_flow", "x")
    assert "KKKK" not in str(caught.value) and "TTTT" not in str(caught.value) and "http" not in str(caught.value)


def test_table_is_checked_against_the_prices(tmp_path):
    days = business_days(D(2025, 1, 2), 60)
    market = make_market({"A00000": [(100, 100)] * 60}, days=days)
    client, _ = server(days)
    kis.run({"A00000": (days[0], days[-1])}, client, tmp_path, log=lambda m: None)
    table, named = investors.build(tmp_path), investors.sectors(tmp_path)
    assert table["foreign"].unique().to_list() == [3e6] and named.rows() == [("A00000", "반도체와 전자")]
    assert investors.check(table, named, market.prices)["wrong"] == []
    late = table.with_columns(pl.col("date").dt.offset_by("1y"))
    assert "봉인 구간의 날짜" in investors.check(late, named, market.prices)["wrong"]
    assert "거래대금이 시세와 다른 비율이 1%를 넘음" in investors.check(
        table.with_columns(value=pl.col("value") * 2), named, market.prices)["wrong"]
    assert "사고판 수량의 합이 0이 아닌 날이 0.5%를 넘음" in investors.check(
        table.with_columns(left_over=50), named, market.prices)["wrong"]


@pytest.mark.parametrize("code, sector", [("032604", "반도체와 전자"), ("074607", "유통"), ("137001", "제약과 바이오"), ("", ""),
                                          ("116409", "은행과 지주회사"), ("105802", "소프트웨어와 인터넷"), ("99", "")])
def test_sector_comes_from_the_industry_code(code, sector):
    assert investors.sector_of(code) == sector


# ---- 값


def with_net(market, net: dict[str, np.ndarray], sectors: dict[str, str] | None = None):
    days = market.prices["date"].unique().sort().to_list()
    rows = [{"date": d, "code": c, "foreign": float(v[t]), "institution": float(v[t]) / 2}
            for c, v in net.items() for t, d in enumerate(days) if np.isfinite(v[t])]
    named = pl.DataFrame(list((sectors or dict.fromkeys(net, "")).items()), schema=["code", "sector"], orient="row")
    return replace(market, net=pl.DataFrame(rows), sectors=named, net_version="investors-x")


def panel_of(net: np.ndarray):
    market = make_market({"A00000": [(100, 100)] * len(net), "B00000": [(100, 100)] * len(net)})
    return build_panel(with_net(market, {"A00000": net}), Universe(count=2), D(2025, 12, 31))


def test_buying_and_streaks_by_hand():
    p = panel_of(np.array([1e9, 2e9, -1e9, 3e9, 4e9, 5e9]))
    a, b = 0, 1
    assert p.factor(Factor(kind="foreign_buying", n=3))[:, a].tolist()[2:] == pytest.approx([2e-3, 4e-3, 6e-3, 12e-3])
    assert p.factor(Factor(kind="both_buying", n=3))[5, a] == pytest.approx(18e-3)
    assert p.factor(Factor(kind="foreign_days", n=3))[:, a].tolist()[2:] == [2, 2, 2, 3]
    streak = p.condition(Condition(left=Factor(kind="foreign_days", n=3), op=">=", right=3))
    assert streak[:, a].tolist() == [False] * 5 + [True]
    assert np.isnan(p.factor(Factor(kind="foreign_buying", n=3))[:, b]).all()  # 자료가 없는 종목은 조건에 들지 않는다


def test_a_day_without_a_row_is_zero_but_outside_is_unknown():
    p = panel_of(np.array([np.nan, 1e9, np.nan, 1e9, np.nan]))
    assert p.net["foreign"][:, 0].tolist()[1:4] == [1e9, 0, 1e9] and np.isnan(p.net["foreign"][[0, 4], 0]).all()


def test_supply_osc_follows_the_formula():
    rng = np.random.default_rng(3)
    net = rng.normal(0, 1e9, 200)
    p = panel_of(net)
    share = pl.Series(net * 1.5).rolling_sum(5) / 1e12
    fast, slow = (share.drop_nulls().ewm_mean(span=n, adjust=False) for n in (12, 26))
    macd = fast - slow
    want = (macd - macd.ewm_mean(span=9, adjust=False)).to_numpy()
    got = p.factor(Factor(kind="supply_osc", n=5))[4:, 0]
    assert np.isnan(got[:30]).all() and np.allclose(got[60:], want[60:], rtol=1e-9)
    level = p.factor(Factor(kind="supply_level", n=78))[:, 0]
    assert level[-1] == pytest.approx((want[-78:] <= want[-1]).mean() * 100)


def test_strong_sector_gets_the_highest_rank():
    days, up = 30, lambda r: [(100 * (1 + r) ** t, 100 * (1 + r) ** t) for t in range(30)]
    table = {f"{k}{i}0000": up(r) for k, r in (("A", 0.02), ("B", 0.01), ("C", -0.01)) for i in range(3)} | {"D00000": up(0.05)}
    sectors = {c: {"A": "전자", "B": "화학", "C": "건설", "D": "혼자"}[c[0]] for c in table}
    market = with_net(make_market(table), {c: np.ones(days) for c in table}, sectors)
    p = build_panel(market, Universe(count=20), D(2025, 12, 31))
    rank = dict(zip(p.codes, p.factor(Factor(kind="sector_strength", n=10))[-1], strict=True))
    assert [round(rank[c]) for c in ("A00000", "B00000", "C00000")] == [100, 67, 33]
    assert np.isnan(rank["D00000"])  # 한 종목뿐인 업종은 순위에 넣지 않는다


def test_later_flows_do_not_change_earlier_values(random_market):
    rng = np.random.default_rng(5)
    codes, days = random_market.prices["code"].unique().sort().to_list(), random_market.prices["date"].n_unique()
    net = {c: rng.normal(0, 1e9, days) for c in codes}
    changed = {c: np.where(np.arange(days) <= 800, v, v * -3) for c, v in net.items()}
    sectors = {c: "가나다"[i % 3] for i, c in enumerate(codes)}
    one, two = (build_panel(with_net(random_market, x, sectors), Universe(count=30), D(2025, 12, 31)) for x in (net, changed))
    for kind in sorted(INVESTOR | {"sector_strength"}):
        f = Factor(kind=kind, n=40)
        assert np.array_equal(one.factor(f)[:801], two.factor(f)[:801], equal_nan=True), kind
        assert np.isfinite(one.factor(f)[400]).any(), kind


def test_flow_strategies_run_and_carry_the_data_version(random_market):
    days = random_market.prices["date"].n_unique()
    rng = np.random.default_rng(9)
    codes = random_market.prices["code"].unique().sort().to_list()
    market = with_net(random_market, {c: rng.normal(0, 1e9, days) for c in codes}, {c: "가나다"[i % 3] for i, c in enumerate(codes)})
    for name, family in (("supply", "investor_buying"), ("empty-supply", "investor_selling")):
        raw = json.loads((REPO / "contracts" / "examples" / f"strategy-spec.{name}.json").read_text(encoding="utf-8"))
        one = StrategySpec.model_validate(raw)
        assert family_of(one) == family
        result = evaluate(one, market, "confirm", D(2022, 1, 1), D(2025, 9, 30), 1)
        assert result.runs["base"].trades > 20 and result.data_version == "synthetic+investors-x"
    assert market.version_for({"close"}) == "synthetic"


def test_selling_needs_every_exit_condition_and_the_text_says_so(random_market):
    """화면에는 하나만 맞아도 파는 것처럼 적혀 있었는데, 계산은 모두 맞을 때만 팔았다."""
    never = Condition(left=CLOSE, op="<", right=0)
    always = Condition(left=CLOSE, op=">", right=0)
    rule = EventRule(entry=[always], exit=[always, never], hold_days=200, max_positions=5)
    said = "\n".join(describe(spec(rule)))
    assert "종가가 0원보다 크다 그리고 종가가 0원보다 작으면 판다" in said
    held = evaluate(spec(rule), random_market, "confirm", D(2022, 1, 1), D(2022, 6, 30), 1).runs["base"]
    assert held.trades <= 6


def test_etf_ideas_cannot_use_flows():
    rule = {"type": "event", "entry": [{"left": {"kind": "foreign_days", "n": 3}, "op": ">=", "right": 3}], "hold_days": 10}
    whole = {"name": "외국인 따라 사기", "reason": "외국인이 이어서 사면 값이 오른다고 본다.", "rule": rule}
    Idea.model_validate(whole | {"universe": {"kind": "kr_stock_top_cap", "count": 300}})
    with pytest.raises(ValueError, match="수급"):
        Idea.model_validate(whole | {"universe": {"kind": "kr_etf", "count": 100}})


def test_rank_in_past_works_for_a_line_and_a_table():
    line = np.array([3.0, 1, 2, 5, 4])
    want = [np.nan, np.nan, 200 / 3, 100, 200 / 3]
    assert np.allclose(osc.rank_in_past(line, 3), want, equal_nan=True)
    assert np.allclose(osc.rank_in_past(np.column_stack([line, line]), 3)[:, 1], want, equal_nan=True)
