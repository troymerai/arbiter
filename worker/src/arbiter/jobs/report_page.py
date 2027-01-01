"""판결 보고서를 화면에 보일 글자로 바꾼다. 웹과 파일로 보내는 HTML이 같은 글자를 쓴다."""

from __future__ import annotations

import json
from html import escape as e

from arbiter.agents.flip import INTRO
from arbiter.agents.graph import MOOT, STATUS_KO, VERDICT_KO, check_line, check_state
from arbiter.agents.report_text import NAMES, format_number, gate_line
from arbiter.agents.shapes import WEAKNESS_KO
from arbiter.contracts import FUNDAMENTAL, INVESTOR, BacktestResult, PageRow, ReportPage, VerdictReport
from arbiter.engine.checks import CATALOG
from arbiter.rule_text import describe
from arbiter.settings import REPO
from arbiter.wording import say_all

OUTCOME = {"pass": ("good", "넘음"), "hold": ("warn", "보류"), "reject": ("bad", "기각"), "not_run": ("none", "아직 안 함")}
STATUS = {"refuted": "good", "confirmed": "bad", "open": "warn"}
STAGE = {"blind": "결과를 보기 전에 나온 반박", "informed": "결과를 본 뒤에 나온 반박"}
METRIC = [("cagr", "연수익률"), ("volatility", "변동성"), ("max_drawdown", "최대 낙폭"), ("sharpe", "샤프 비율"),
          ("sortino", "소르티노 비율")]
VERDICT = {"pass": "통과", "hold": "보류", "reject": "기각"}
_SVG = ('<svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="2" '
        'aria-hidden="true">')
ICON = {k: f"{_SVG}{shape}</svg>" for k, shape in {
    "good": '<circle cx="9" cy="9" r="8" fill="currentColor"/><path d="M5 9.3l2.7 2.6L13 6.5" stroke="var(--bg)"/>',
    "bad": '<circle cx="9" cy="9" r="8"/><path d="M6.3 6.3l5.4 5.4M11.7 6.3l-5.4 5.4"/>',
    "warn": '<circle cx="9" cy="9" r="8"/><path d="M9 5v4.6M9 12v1.5"/>', "none": '<path d="M5 9h8"/>'}.items()}
PATH = ("더 잃었다고 쳤는데 성과가 좋아진 것은 남은 현금이 달라져 그 뒤에 산 종목이 바뀌었기 때문이다. "
        "이 규칙의 성과는 매매 하나로도 이만큼 움직인다.")


def _checks(checks: dict, base: float) -> list[PageRow]:
    """base는 기본 규칙의 연 초과 성과다."""
    rows = []
    for k, c in checks.items():
        moot = bool(c.get("moot"))
        notes = [MOOT] if moot else []
        if k == "delisting_zero" and c["numbers"]["excess_cagr"] > base + 0.001:
            notes.append(PATH)
        state = "none" if moot else "warn" if c["suspicious"] else "good"
        rows.append(PageRow(title=CATALOG[k][1] if k in CATALOG else k, state=state, mark=check_state(c),
                            text=check_line(c), note=" ".join(notes)))
    return rows


def _sources(factors: set[str]) -> str:
    """그 전략이 실제로 쓴 자료의 출처만 적는다."""
    used = ["시세 출처는 금융위원회와 공공데이터포털", "금리 출처는 한국은행"]
    if factors & FUNDAMENTAL:
        used.append("재무 자료 출처는 금융감독원 전자공시시스템")
    if factors & INVESTOR:
        used.append("외국인과 기관의 매매 자료 출처는 한국투자증권")
    if "sector_strength" in factors:
        used.append("업종은 표준산업분류를 묶은 것")
    return ", ".join(used) + "이다."


def make_page(report: VerdictReport, result: BacktestResult | dict, checks: dict) -> ReportPage:
    result = BacktestResult.model_validate(result)
    base, spec, v = result.runs["base"], report.spec, report.versions
    both = {"strategy": base.strategy.model_dump(), "benchmark": base.benchmark.model_dump()}
    number = lambda key, value: "-" if value is None else format_number(f"x.{key}", value)  # noqa: E731
    pct = lambda x: f"{x * 100:.1f}%"  # noqa: E731
    sealed = "봉인 구간(2026년)은 아직 열지 않았다" if report.draft else "봉인 구간(2026년)까지 봤다"
    return ReportPage(
        report_id=report.report_id, name=spec.name, verdict=report.verdict, verdict_text=VERDICT_KO[report.verdict],
        draft=report.draft, headline=report.headline,
        facts=[report.data_note, f"확인 구간 {result.start}부터 {result.end}까지",
               f"이 계열을 시험한 횟수 {report.trial_count}번", sealed],
        reasons=report.reasons,
        metrics=[(ko, *(number(k, both[who][k]) for who in ("strategy", "benchmark"))) for k, ko in METRIC],
        years=[(y, pct(a), pct(b), f"{(a - b) * 100:+.1f}%p") for y, (a, b) in base.yearly.items()],
        gates=[PageRow(title=NAMES.get(g.gate, g.gate), state=OUTCOME[g.outcome][0], mark=OUTCOME[g.outcome][1],
                       text=gate_line(g.gate, g.value, g.threshold, g.detail)) for g in report.gates],
        strongest_rebuttal=report.strongest_rebuttal,
        rebuttals=[PageRow(title=r.claim, state=STATUS[r.status], mark=STATUS_KO[r.status], text=r.finding,
                           note=f"{WEAKNESS_KO.get(r.weakness, r.weakness)} ({STAGE[r.stage]})")
                   for r in report.rebuttals],
        checks=_checks(checks, base.excess_cagr), flip_intro=INTRO if report.verdict != "pass" else "",
        flip_conditions=report.flip_conditions, original_text=spec.original_text, rule=describe(spec),
        interpretations=spec.interpretations,
        cautions=["과거 성과는 앞으로의 수익을 보장하지 않으며, 매매를 권하는 글이 아니다.",
                  "주식의 현금 배당은 넣지 않았다. 수수료와 슬리피지는 가정한 값이고, 남는 현금에는 이자를 주지 않았다.",
                  f"상장폐지된 종목은 마지막 종가로 정리한 것으로 계산했다({base.delisted_exits}건)."],
        sources=f"{_sources(spec.factors())} "
                f"코드 {v.code}, 모델 {v.model}, 자료 {v.data}, 관문 {v.gates}판, 구간 {v.segments}판, 비용 {v.costs}판.",
        equity=[(d, round(a, 5), round(b, 5)) for d, a, b in result.equity])


SAID = {"headline", "facts", "reasons", "gates", "strongest_rebuttal", "rebuttals", "checks", "flip_intro",
        "flip_conditions", "rule", "interpretations"}  # 이름과 적은 글은 쓴 그대로 둔다


# ---------------------------------------------------------------- 파일로 보내는 한 장짜리 HTML

STATIC = REPO / "web" / "src" / "main" / "resources" / "static"


def _list(items: list[str]) -> str:
    return '<ul class="rows text">' + "".join(f"<li>{e(x)}</li>" for x in items) + "</ul>" if items else ""


def _rows(rows: list[PageRow]) -> str:
    return '<ul class="rows gate">' + "".join(
        f'<li class="{r.state}">{ICON[r.state]}<b>{e(r.title)}</b><span class="v">{e(r.mark)}</span>'
        + "".join(f"<small>{e(x)}</small>" for x in (r.text, r.note) if x) + "</li>" for r in rows) + "</ul>"


def _rule(lines: list[str]) -> str:
    return '<dl class="rows rule">' + "".join(
        f"<div><dt>{e(k if said else '')}</dt><dd>{e(said or k)}</dd></div>"
        for k, _, said in (x.partition(": ") for x in lines)) + "</dl>"


def render(p: ReportPage, failures: list[str] = ()) -> str:
    """파일 하나로 보는 보고서. 웹의 판결 화면과 같은 모양이고, 글꼴은 컴퓨터에 있는 것을 쓴다."""
    p = ReportPage.model_validate(p.model_dump() | say_all(p.model_dump(include=SAID)))
    css, script = ((STATIC / name).read_text(encoding="utf-8") if (STATIC / name).exists() else ""
                   for name in ("app.css", "report.js"))
    equity = e(json.dumps(p.model_dump(mode="json")["equity"]))
    figures = "".join(f"<div><dt>{e(name)}</dt><dd>{e(ours)}<small>벤치마크 {e(base)}</small></dd></div>"
                      for name, ours, base in p.metrics)
    years = "".join("<tr>" + "".join(f"<td>{e(v)}</td>" for v in row) + "</tr>" for row in p.years)
    meant = f"<h3>전략 해석 내용</h3>{_list(p.interpretations)}" if p.interpretations else ""
    quote = f'<blockquote class="quote">{e(p.strongest_rebuttal)}</blockquote>' if p.strongest_rebuttal else ""
    intro = f'<p class="sub">{e(p.flip_intro)}</p>' if p.flip_intro else ""
    notes = f"<section><h2>실행 중 발생한 오류</h2>{_list(list(failures))}</section>" if failures else ""
    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{e(p.name)} 판결 보고서</title>
<style>{css}</style></head><body>
<header><div class="w"><span class="logo">ARBITER</span></div></header>
<main><div class="band"><div class="w">
<div class="vd"><strong>{VERDICT[p.verdict]}</strong><div><h1>{e(p.name)}</h1><p>{e(p.headline)}</p></div></div>
<dl class="figs">{figures}</dl>
<div class="key"><span>{e(p.name)}</span><span>벤치마크 (같은 종목군 동일 비중)</span></div>
<div class="chart" data-equity="{equity}"></div>
<p class="soon">{e(". ".join(p.facts))}.{" 잠정 판결." if p.draft else ""}</p>
</div></div><div class="w">
<div class="two"><section><h2>심사 기준</h2>{_rows(p.gates)}</section>
<section><h2>규칙</h2><blockquote class="quote">“{e(p.original_text)}”</blockquote>{_rule(p.rule)}{meant}</section></div>
<section><h2>판정 근거</h2>{_list(p.reasons)}</section>
<section><h2>반박</h2>{quote}{_rows(p.rebuttals) if p.rebuttals else '<p class="sub">제기된 반박이 없습니다.</p>'}</section>
<div class="two"><section><h2>연도별 초과수익</h2>
<div class="bars" data-kind="gap" data-table="years" data-title="연도별 초과수익"></div>
<table id="years"><thead><tr><th>연도</th><th>전략</th><th>벤치마크</th><th>차이</th></tr></thead>
<tbody>{years}</tbody></table></section>
<section><h2>판정 변경 조건</h2>{intro}{_list(p.flip_conditions)}</section></div>
<section><h2>추가 검사</h2>{_rows(p.checks)}</section>{notes}
</div></main>
<footer><div class="w">
<span>과거 성과는 앞으로의 수익을 보장하지 않습니다. 매매를 권하지 않습니다.</span>
<span>데이터 금융위원회, 한국은행, DART, 한국투자증권</span></div>
</footer><script>{script}</script></body></html>
"""
