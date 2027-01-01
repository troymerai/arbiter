"""보고서 화면: 글자가 계산 결과와 같고, 모델이 쓴 글이 HTML로 끼어들지 못한다."""

from __future__ import annotations

import json

import pytest

from arbiter.contracts import StrategySpec, VerdictReport
from arbiter.jobs.report_page import make_page, render
from arbiter.rule_text import describe
from arbiter.settings import REPO

from .specs import spec

EX = REPO / "contracts" / "examples"


@pytest.fixture
def made():
    report, result = (json.loads((EX / name).read_text(encoding="utf-8"))
                      for name in ("verdict-report.fake.json", "backtest-result.fake.json"))
    return report, result


def test_page_escapes_model_text(made):
    report, result = made
    report["headline"] = "<script>alert(1)</script>"
    html = render(make_page(VerdictReport.model_validate(report), result, {}), ["<b>x</b>"])
    assert "<script>alert" not in html and "&lt;b&gt;x" in html
    assert "최종 검증 기간(2026년)은 아직 확인하지 않음" in html and "봉인" not in html and "관문" not in html


def test_page_shows_the_calculated_numbers(made):
    report, result = made
    page = make_page(VerdictReport.model_validate(report), result, {
        "capacity": {"name": "capacity", "suspicious": True, "moot": False, "numbers": {"share_over_1pct": 0.4032}}})
    base = result["runs"]["base"]
    assert page.metrics[0] == ("연수익률", f"{base['strategy']['cagr'] * 100:.1f}%", f"{base['benchmark']['cagr'] * 100:.1f}%")
    assert [y[0] for y in page.years] == list(base["yearly"]) and len(page.gates) == len(report["gates"])
    assert page.checks[0].mark == "의심스러움" and page.checks[0].text.endswith("40.3%")
    assert abs(page.equity[-1][1] - result["equity"][-1][1]) < 1e-5


@pytest.mark.parametrize("name, words", [
    ("high250", ["종가가 직전 250일의 가장 높은 종가보다 크다", "산 지 20거래일이 지나면 판다"]),
    ("matrend", ["20일 이동평균이 60일 이동평균을 아래에서 위로 넘어선다", "60일 이동평균보다 작으면 판다"]),
    ("momentum", ["20일 전까지의 230일 수익률이 큰 순서로 30종목", "매달 마지막 거래일의 종가로"])])
def test_rule_in_plain_words(name, words):
    raw = json.loads((EX / f"strategy-spec.{name}.json").read_text(encoding="utf-8"))
    said = "\n".join(describe(StrategySpec.model_validate(raw)))
    assert all(w in said for w in words), said


def test_rule_words_for_limits_and_numbers():
    rule = {"type": "event", "entry": [{"left": {"kind": "volume_ratio", "n": 20}, "op": ">=", "right": 2.5},
                                       {"left": {"kind": "return", "n": 5}, "op": "<", "right": -0.1}],
            "hold_days": 10, "stop_loss": 0.07, "take_profit": 0.2}
    said = "\n".join(describe(spec(rule)))
    for words in ("오늘 거래량(배)이 2.5배보다 크거나 같다 그리고 최근 5일 수익률이 -10%보다 작다", "7% 내리면", "20% 오르면"):
        assert words in said, said


def test_names_used_only_in_the_code_are_not_shown():
    from arbiter.rule_text import outside

    assert outside("거래대금 강도 오실레이터(flow_osc)는 방향일 뿐이다") == "거래대금 강도 오실레이터는 방향일 뿐이다"
    assert outside("20일_낙폭_매수") == "20일 낙폭 매수" and outside("자기자본이익률(ROE)") == "자기자본이익률(ROE)"


@pytest.mark.parametrize("trades, detail, gap, headline", [
    (94, "매매 94건, 4개 연도에서 발생", -0.0271, "매매가 94건뿐이라 판단을 보류한다. 지금까지는 비교 기준보다 연 2.7%p 덜 벌었다."),
    (140, "매매 140건, 3개 연도에서 발생", 0.015, "매매가 난 해가 모자라 판단을 보류한다. 지금까지는 비교 기준보다 연 1.5%p 더 벌었다.")])
def test_too_few_trades_is_said_first(made, trades, detail, gap, headline):
    """비교 기준에 졌는데도 기각이 아니라 보류인 까닭이 보고서 어디에도 없었다."""
    from arbiter.jobs.verify import sample_first

    report, result = made
    assert sample_first(report, result) == report  # 표본이 넉넉하면 그대로 둔다
    gate = next(g for g in report["gates"] if g["gate"] == "min_sample")
    gate |= {"outcome": "hold", "value": trades, "detail": detail}
    result["runs"]["base"]["excess_cagr"] = gap
    out = sample_first(report, result)
    assert out["headline"] == headline and out["reasons"][1:] == report["reasons"]
    assert out["reasons"][0].startswith(detail.removesuffix("에서 발생") + "로는 자료가 모자란다.")


def test_the_last_look_fixes_turned_words_and_cut_sentences(made):
    """"우연이 아닐 확률"을 "우연 확률"로 줄이면 뜻이 반대가 된다. 글이 "거래대금의 1%"에서 잘린 확인도 있었다."""
    from arbiter.jobs.verify import last_look

    report = made[0]
    one = report["rebuttals"][0]
    checks = {"capacity": {"name": "capacity", "suspicious": True, "moot": False, "numbers": {"share_over_1pct": 0.133}}}
    for before, after in (
            ("반영한 우연 확률이 15.4%다. 우연이 아닐 확률은 낮다.", "반영한 우연이 아닐 확률이 15.4%다. 우연이 아닐 확률은 낮다."),
            ("비교 기준보다 연 -8.0%p 뒤졌다. 앞쪽은 -8.3% 적었다.", "비교 기준보다 연 8.0%p 뒤졌다. 앞쪽은 8.3% 적었다."),
            ("전략 -35.0% 대 기준 -24.2%다.", "전략 -35.0% 대 기준 -24.2%다."),
            ("시장 전체이 같이 올랐다.", "시장 전체가 같이 올랐다."),
            ("10억 원으로 굴릴 때 하루 거래대금의 1%", "검사 결과가 의심스러움으로 나왔다. 10억 원일 때 하루 거래대금의 1%를 넘게 사는 매매의 비율 13.3%")):
        report["rebuttals"][0] = one | {"finding": before, "check": "capacity"}
        assert last_look(report, checks)["rebuttals"][0]["finding"] == after
    report["rebuttals"][0] = one | {"finding": "잘린 글", "check": None}
    assert last_look(report, checks)["rebuttals"][0]["finding"] == "잘린 글"


def test_a_result_that_looks_better_after_losing_more_is_explained(made):
    """한 종목을 전액 잃었다고 쳤는데 성과가 좋아진 보고서가 있었다. 계산은 맞지만 까닭이 없으면 틀린 숫자로 보인다."""
    from arbiter.jobs.report_page import PATH

    report, result = made
    base = result["runs"]["base"]["excess_cagr"]
    for excess, told in ((base - 0.01, False), (base, False), (base + 0.02, True)):
        check = {"name": "delisting_zero", "suspicious": False, "moot": False,
                 "numbers": {"excess_cagr": excess, "delisted_exits": 1}}
        row = make_page(VerdictReport.model_validate(report), result, {"delisting_zero": check}).checks[0]
        assert (PATH in row.note) is told
