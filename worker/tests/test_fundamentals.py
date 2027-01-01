"""재무 값. 보고서가 나온 다음 거래일부터만 쓰이는지, 나중에 정정된 값이 과거에 섞이지 않는지 본다."""

from __future__ import annotations

import datetime as dt
import io
import json
import zipfile
from dataclasses import replace

import httpx
import numpy as np
import polars as pl
import pytest

from arbiter.collect import dart
from arbiter.collect.public_data import CollectError, DailyLimitReached
from arbiter.contracts import Factor, Universe
from arbiter.engine.panel import build_panel
from arbiter.market.fundamentals import COLUMNS, MAX_AGE, check, read_filing, timeline
from tests.conftest import business_days, make_market

D = dt.date
WON = '<unit id="KRW"><measure>iso4217:KRW</measure></unit><unit id="USD"><measure>iso4217:USD</measure></unit>'


def xbrl(values: list[tuple], extra: str = "") -> bytes:
    """values: (계정, 구분, 시작일이나 None, 끝날, 값, 단위)"""
    contexts, facts = [], []
    for k, (name, scope, start, end, value, *unit) in enumerate(values):
        period = f"<instant>{end}</instant>" if start is None else f"<startDate>{start}</startDate><endDate>{end}</endDate>"
        contexts.append(f'<context id="c{k}"><entity><identifier scheme="x">1</identifier></entity><period>{period}</period>'
                        f'<scenario><xbrldi:explicitMember dimension="x">ifrs-full:{scope}Member</xbrldi:explicitMember></scenario></context>')
        prefix = "dart" if name == "OperatingIncomeLoss" else "ifrs-full"
        facts.append(f'<{prefix}:{name} contextRef="c{k}" unitRef="{unit[0] if unit else "KRW"}">{value}</{prefix}:{name}>')
    text = ('<xbrl xmlns="http://www.xbrl.org/2003/instance" xmlns:xbrldi="http://xbrl.org/2006/xbrldi" xmlns:ifrs-full="i" '
            f'xmlns:dart="d">{"".join(contexts)}{WON}{"".join(facts)}{extra}</xbrl>')
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("a.xbrl", text)
    return out.getvalue()


def quarter(end: str, start: str, year: str, before: tuple[str, str, str], assets, ytd, ytd_before, q=None, q_before=None, scope="Consolidated"):
    """한 분기 보고서의 값들. before는 (1년 전 끝날, 누적 시작, 분기 시작)이다."""
    rows = [("Assets", scope, None, end, assets), ("Equity", scope, None, end, assets // 2)]
    for name in ("OperatingIncomeLoss", "ProfitLoss"):
        rows += [(name, scope, year, end, ytd), (name, scope, before[1], before[0], ytd_before)]
        if q is not None:
            rows += [(name, scope, start, end, q), (name, scope, before[2], before[0], q_before)]
    return xbrl(rows)


def row(name: str, no: str) -> dict:
    return {"stock": "A00000", "rcept_no": no, "rcept_dt": no[:8], "report_nm": name}


ANNUAL_2020 = read_filing(row("사업보고서 (2020.12)", "20210315000001"), quarter(
    "2020-12-31", "2020-10-01", "2020-01-01", ("2019-12-31", "2019-01-01", "2019-10-01"), 1000, 100, 80))
NINE_2020 = read_filing(row("분기보고서 (2020.09)", "20201113000001"), quarter(
    "2020-09-30", "2020-07-01", "2020-01-01", ("2019-09-30", "2019-01-01", "2019-07-01"), 900, 70, 60, 25, 20))
FIRST_2021 = read_filing(row("분기보고서 (2021.03)", "20210514000001"), quarter(
    "2021-03-31", "2021-01-01", "2021-01-01", ("2020-03-31", "2020-01-01", "2020-01-01"), 1100, 40, 10))
HALF_2021 = read_filing(row("반기보고서 (2021.06)", "20210813000001"), quarter(
    "2021-06-30", "2021-04-01", "2021-01-01", ("2020-06-30", "2020-01-01", "2020-04-01"), 1200, 90, 30, 50, 20))


def test_last_four_quarters_by_hand():
    rows = timeline([NINE_2020, ANNUAL_2020, FIRST_2021, HALF_2021])
    annual, first, half = rows[1:]
    assert (annual["operating_year"], annual["operating_q"], annual["operating_q_before"]) == (100, 100 - 70, 80 - 60)
    assert (first["operating_year"], first["operating_q"], first["operating_q_before"]) == (40 + 100 - 10, 40, 10)
    assert (half["operating_year"], half["operating_q"], half["operating_q_before"]) == (90 + 100 - 30, 50, 20)
    assert rows[0]["operating_year"] is None  # 지난 사업보고서가 없으면 네 분기를 더할 수 없다
    assert half["known"] == D(2021, 8, 14) and half["until"] == D(2021, 8, 13) + dt.timedelta(MAX_AGE)


def test_a_correction_counts_only_from_the_day_it_was_filed():
    fixed = read_filing(row("[기재정정]사업보고서 (2020.12)", "20210702000009"), quarter(
        "2020-12-31", "2020-10-01", "2020-01-01", ("2019-12-31", "2019-01-01", "2019-10-01"), 1000, 55, 80))
    rows = timeline([ANNUAL_2020, FIRST_2021, fixed])
    assert [(r["known"], r["operating_year"]) for r in rows] == [
        (D(2021, 3, 16), 100), (D(2021, 5, 15), 130), (D(2021, 7, 3), 40 + 55 - 10)]
    assert rows[2]["end"] == D(2021, 3, 31) and rows[2]["until"] == rows[1]["until"]  # 가장 최근 기간은 그대로다


def test_a_filing_in_the_wrong_unit_is_skipped_until_another_agrees():
    def sized(no: str, assets: float):
        return replace(FIRST_2021, rcept_no=no, values=FIRST_2021.values | {"assets": assets})

    slip, fixed = sized("20210516000001", 1_100_000), sized("20210517000001", 1100)
    assert [r["assets"] for r in timeline([ANNUAL_2020, slip, fixed])] == [1000, 1100]
    grown = sized("20210816000001", 1_200_000)  # 다음 보고서도 그 크기면 정말로 커진 것이다
    assert [r["assets"] for r in timeline([ANNUAL_2020, slip, grown])] == [1000, 1_200_000]


def test_reader_leaves_out_what_it_cannot_trust():
    name = row("사업보고서 (2020.12)", "20210315000001")
    both = xbrl([("Assets", "Separate", None, "2020-12-31", 5), ("ProfitLoss", "Separate", "2020-01-01", "2020-12-31", 1),
                 ("Assets", "Consolidated", None, "2020-12-31", 9), ("ProfitLoss", "Consolidated", "2020-01-01", "2020-12-31", 2)])
    assert read_filing(name, both).scope == "연결" and read_filing(name, both).values["assets"] == 9
    dollars = xbrl([("Assets", "Consolidated", None, "2020-12-31", 9, "USD"), ("ProfitLoss", "Consolidated", "2020-01-01", "2020-12-31", 2, "USD")])
    assert read_filing(name, dollars) is None
    other_year = xbrl([("Assets", "Consolidated", None, "2019-12-31", 9), ("ProfitLoss", "Consolidated", "2019-01-01", "2019-12-31", 2)])
    assert read_filing(name, other_year) is None


def facts_table(rows: list[dict]) -> pl.DataFrame:
    return pl.DataFrame(rows, schema=COLUMNS, orient="row")


def test_values_are_used_from_the_next_trading_day():
    days = business_days(D(2021, 5, 3), 260)
    market = make_market({"A00000": [(100, 100)] * 260, "B00000": [(100, 100)] * 260}, days=days)
    panel = build_panel(replace(market, facts=facts_table(timeline([ANNUAL_2020, FIRST_2021]))), Universe(count=2), D(2022, 12, 31))
    at = {d: i for i, d in enumerate(panel.dates)}
    a, b = panel.codes.index("A00000"), panel.codes.index("B00000")
    book = panel.factor(Factor(kind="book_to_price"))[:, a]
    assert book[at[D(2021, 5, 14)]] == 500 / 1e12 and book[at[D(2021, 5, 17)]] == 550 / 1e12  # 금요일 접수, 월요일부터
    assert panel.factor(Factor(kind="profitability"))[at[D(2021, 5, 17)], a] == pytest.approx(130 / 1100)
    assert panel.factor(Factor(kind="earnings_growth"))[at[D(2021, 5, 17)], a] == pytest.approx((40 - 10) / 1100)
    assert panel.factor(Factor(kind="roe"))[at[D(2021, 5, 17)], a] == pytest.approx(130 / 550)
    last = D(2021, 5, 14) + dt.timedelta(MAX_AGE)
    assert np.isfinite(book[[i for d, i in at.items() if d <= last]]).all()
    assert np.isnan(book[[i for d, i in at.items() if d > last]]).all()  # 새 보고서가 끊기면 쓰지 않는다
    assert np.isnan(panel.factor(Factor(kind="book_to_price"))[:, b]).all()


# ---- 받기


def fake(replies: dict[str, list]) -> tuple[dart.Dart, list[str]]:
    seen: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        name = request.url.path.rsplit("/", 1)[-1]
        seen.append(name)
        got = replies[name].pop(0) if len(replies[name]) > 1 else replies[name][0]
        return httpx.Response(200, content=got if isinstance(got, bytes) else json.dumps(got).encode())

    return dart.Dart(httpx.MockTransport(answer), sleep=lambda s: None), seen


NONE = {"status": "013", "message": "조회된 데이타가 없습니다."}
LISTING = {"status": "000", "message": "정상", "total_page": 1, "list": [
    {"rcept_no": "20210315000001", "rcept_dt": "20210315", "report_nm": "사업보고서 (2020.12)"},
    {"rcept_no": "20210320000002", "rcept_dt": "20210320", "report_nm": "[첨부정정]사업보고서 (2020.12)"},
    {"rcept_no": "20210514000001", "rcept_dt": "20210514", "report_nm": "분기보고서 (2021.03)"},
    {"rcept_no": "20210601000001", "rcept_dt": "20210601", "report_nm": "주주총회소집공고"}]}


def corp_zip() -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("CORPCODE.xml", "<result><list><corp_code>1</corp_code><stock_code> </stock_code><modify_date>1</modify_date></list>"
                   "<list><corp_code>00000007</corp_code><stock_code>A00000</stock_code><modify_date>20200101</modify_date></list></result>")
    return out.getvalue()


def test_download_keeps_what_it_has(tmp_path):
    client, seen = fake({"corpCode.xml": [corp_zip()], "list.json": [LISTING], "fnlttXbrl.xml": [xbrl([]), NONE]})
    client.cfg = client.cfg | {"together": 1}
    out = dart.run(["A00000", "Z00000"], client, tmp_path, log=lambda m: None)
    assert (out["filings"], out["받음"], out["없음"], out["unknown"]) == (3, 1, 2, ["Z00000"]) and not out["failed"]
    assert (tmp_path / "A00000/20210315000001.zip").exists() and (tmp_path / "A00000/20210514000001.none").exists()
    before = len(seen)
    again = dart.run(["A00000"], client, tmp_path, log=lambda m: None)
    assert again["있음"] == 2 and len(seen) == before  # 다시 돌려도 새로 부르지 않는다


def test_download_stops_at_the_limit_and_hides_the_key(tmp_path, monkeypatch):
    monkeypatch.setattr(dart, "secret", lambda name: "K" * 40)
    client, _ = fake({"list.json": [{"status": "020", "message": "사용한도를 초과하였습니다."}]})
    with pytest.raises(DailyLimitReached):
        client.get("list.json")

    def broken(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {request.url}")

    client = dart.Dart(httpx.MockTransport(broken), sleep=lambda s: None)
    with pytest.raises(CollectError) as caught:
        client.get("list.json")
    assert "KKKK" not in str(caught.value) and "ConnectError" in str(caught.value) and client.calls == 4


def test_report_codes():
    assert [dart.report_code(x) for x in ("사업보고서 (2020.12)", "반기보고서 (2020.06)", "분기보고서 (2020.03)", "[기재정정]분기보고서 (2020.09)")] \
        == ["11011", "11012", "11013", "11014"]


def test_check_finds_values_used_too_early():
    good = {"stock": "000010", "rcept_no": "20210517000001", "known": dt.date(2021, 5, 18), "end": dt.date(2021, 3, 31),
            "assets": 100.0, "equity": 50.0}
    table = pl.DataFrame([good, good | {"known": dt.date(2021, 5, 17)}, good | {"rcept_no": "20210817000001", "net_year": 9e9,
                          "known": dt.date(2021, 8, 18), "assets": 5000.0, "equity": 6000.0}], schema=COLUMNS)
    got = check(table, ["000020 읽지 못함"])
    assert got["wrong"] == ["000010 20210517000001"] and got["unread"] == 1
    assert all(got["strange"].values()) and got["per_year"][0]["no_net_year"] == 0.667
    assert not check(table[:1], [])["wrong"]


@pytest.mark.parametrize("no, listed, used", [
    ("20250828000123", "20231113", D(2025, 8, 28)),  # 나중에 다시 올린 보고서. 목록에는 처음 날짜가 남아 있다
    ("20210316001231", "20210317", D(2021, 3, 17))])  # 저녁에 내서 다음 날 접수로 친 보고서
def test_the_later_of_the_two_dates_is_the_filing_date(no, listed, used):
    body = quarter("2020-12-31", "2020-10-01", "2020-01-01", ("2019-12-31", "2019-01-01", "2019-10-01"), 1000, 100, 80)
    assert read_filing(row("사업보고서 (2020.12)", no) | {"rcept_dt": listed}, body).filed == used
