"""판결 보고서를 한 장짜리 HTML로 만든다. 웹 화면이 생기기 전까지 초안을 읽는 용도다."""

from __future__ import annotations

import json
from html import escape

from arbiter.agents.graph import MOOT, check_line
from arbiter.agents.report_text import NAMES, format_number, gate_line
from arbiter.agents.shapes import WEAKNESS_KO
from arbiter.contracts import VerdictReport
from arbiter.engine.checks import CATALOG

VERDICT = {"pass": "통과", "hold": "판단 보류", "reject": "기각"}
OUTCOME = {"pass": "✓ 넘음", "hold": "△ 보류", "reject": "✕ 기각", "not_run": "아직 안 함"}
STATUS = {"refuted": "아닌 것으로 확인", "confirmed": "사실로 확인", "open": "아직 모름"}
METRIC = [("cagr", "연수익률"), ("volatility", "변동성"), ("max_drawdown", "최대 낙폭"), ("sharpe", "샤프 비율"),
          ("sortino", "소르티노 비율")]

CSS = """
:root{color-scheme:light;--page:#f9f9f9;--surface:#fff;--ink:#191919;--ink2:#666;--grid:#e7e7e7;--axis:#c2c2c2;
--s1:#257de0;--s2:#f47230}
@media(prefers-color-scheme:dark){:root{color-scheme:dark;--page:#0b0b0b;--surface:#191919;--ink:#efefef;--ink2:#9c9c9c;
--grid:#303030;--axis:#474747;--s1:#338ced;--s2:#e76624}}
*{box-sizing:border-box}body{margin:0;background:var(--page);color:var(--ink);font:16px/1.65 Pretendard,"Malgun Gothic",
system-ui,sans-serif}main{max-width:860px;margin:0 auto;padding:32px 20px 64px}h1{font-size:26px;line-height:1.4;margin:4px 0 8px}
h2{font-size:18px;margin:36px 0 10px}p,li{max-width:68ch}li{margin-bottom:8px}.meta{color:var(--ink2);font-size:14px}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:14.5px}th,td{text-align:left;padding:8px 10px 8px 0;
border-bottom:1px solid var(--grid);vertical-align:top}th{color:var(--ink2);font-weight:500}td.n,th.n{text-align:right;
font-variant-numeric:tabular-nums;white-space:nowrap}.k{white-space:nowrap}table.text{min-width:560px}.chart{background:var(--surface);
border:1px solid var(--grid);border-radius:8px;padding:14px;position:relative;overflow-x:auto}
.chart svg{display:block;width:100%;min-width:600px;height:auto}
.legend{display:flex;gap:18px;font-size:13px;color:var(--ink2);margin-bottom:6px}.legend i{display:inline-block;width:14px;
height:3px;border-radius:2px;margin-right:6px;vertical-align:middle}.tip{position:absolute;pointer-events:none;display:none;
background:var(--surface);border:1px solid var(--axis);border-radius:6px;padding:6px 10px;font-size:13px;white-space:nowrap}
pre{white-space:pre-wrap;font-size:13px;background:var(--surface);border:1px solid var(--grid);border-radius:8px;padding:12px}
"""

SCRIPT = """
const d=JSON.parse(document.getElementById('eq').textContent),box=document.querySelector('.chart'),svg=box.querySelector('svg'),
tip=box.querySelector('.tip'),line=svg.querySelector('.cross'),W=820,L=46,R=70,n=d.length;
svg.addEventListener('pointermove',e=>{const r=svg.getBoundingClientRect(),x=(e.clientX-r.left)/r.width*W;
let i=Math.round((x-L)/(W-L-R)*(n-1));i=Math.max(0,Math.min(n-1,i));const px=L+i/(n-1)*(W-L-R);
line.setAttribute('x1',px);line.setAttribute('x2',px);line.style.display='';const f=v=>((v-1)*100).toFixed(1)+'%';
tip.textContent=`${d[i][0]}  전략 ${f(d[i][1])}  비교 기준 ${f(d[i][2])}`;tip.style.display='block';
const left=px/W*r.width;tip.style.left=Math.min(left+22,r.width-tip.offsetWidth)+'px';tip.style.top='44px'});
svg.addEventListener('pointerleave',()=>{tip.style.display='none';line.style.display='none'});
"""


def _chart(equity: list) -> str:
    width, height, left, right, top, bottom = 820, 300, 46, 70, 12, 26
    values = [v for row in equity for v in row[1:]]
    low, high = min(values), max(values)
    pad = (high - low) * 0.06 or 0.05
    low, high = low - pad, high + pad
    n = len(equity)
    x = lambda i: left + i / (n - 1) * (width - left - right)  # noqa: E731
    y = lambda v: top + (high - v) / (high - low) * (height - top - bottom)  # noqa: E731
    span = high - low
    step = next(s for s in (0.05, 0.1, 0.2, 0.25, 0.5, 1, 2, 5, 10, 50) if span / s <= 6)
    parts, tick = [], int(low / step) * step
    while tick <= high:
        if tick >= low:
            base = abs(tick - 1) < 1e-9
            parts.append(f'<line x1="{left}" x2="{width - right}" y1="{y(tick):.1f}" y2="{y(tick):.1f}" '
                         f'stroke="var(--{"axis" if base else "grid"})"/><text x="{left - 8}" y="{y(tick) + 4:.1f}" '
                         f'text-anchor="end" font-size="12" fill="var(--ink2)">{(tick - 1) * 100:.0f}%</text>')
        tick += step
    for i in range(1, n):
        if equity[i][0][:4] != equity[i - 1][0][:4]:
            parts.append(f'<text x="{x(i):.1f}" y="{height - 6}" font-size="12" fill="var(--ink2)">{equity[i][0][:4]}</text>')
    ends = [y(equity[-1][1]), y(equity[-1][2])]
    if abs(ends[0] - ends[1]) < 16:
        mid, up = sum(ends) / 2, ends[0] <= ends[1]
        ends = [mid - 8, mid + 8] if up else [mid + 8, mid - 8]
    for k, name, color in ((2, "비교 기준", "s2"), (1, "전략", "s1")):
        points = " ".join(f"{x(i):.1f},{y(row[k]):.1f}" for i, row in enumerate(equity))
        parts.append(f'<polyline points="{points}" fill="none" stroke="var(--{color})" stroke-width="2" '
                     f'stroke-linejoin="round"/><text x="{width - right + 6}" y="{ends[k - 1] + 4:.1f}" font-size="12.5" '
                     f'fill="var(--ink)">{name}</text>')
    parts.append(f'<line class="cross" y1="{top}" y2="{height - bottom}" stroke="var(--axis)" style="display:none"/>')
    return (f'<div class="chart"><div class="legend"><span><i style="background:var(--s1)"></i>전략</span><span>'
            f'<i style="background:var(--s2)"></i>같은 종목군의 동일가중</span></div><svg viewBox="0 0 {width} {height}" '
            f'role="img" aria-label="누적 수익 그래프. 값은 아래 연도별 표에 있다">{"".join(parts)}</svg><div class="tip"></div></div>')


def _table(head: list[str], rows: list[list[str]], numeric: tuple[int, ...] = (), one_line: tuple[int, ...] = (0,)) -> str:
    cell = lambda tag, i, v: f'<{tag}{" class=n" if i in numeric else " class=k" if i in one_line else ""}>{v}</{tag}>'  # noqa: E731
    top = "".join(cell("th", i, escape(h)) for i, h in enumerate(head))
    body = "".join("<tr>" + "".join(cell("td", i, v) for i, v in enumerate(r)) + "</tr>" for r in rows)
    kind = "" if numeric else ' class="text"'
    return f'<div class="scroll"><table{kind}><thead><tr>{top}</tr></thead><tbody>{body}</tbody></table></div>'


def render(report: VerdictReport, result: dict, checks: dict, failures: list[str]) -> str:
    e, spec, base = escape, report.spec, result["runs"]["base"]
    pct = lambda v: f"{v * 100:.1f}%"  # noqa: E731
    metric = [[e(ko), *(e(format_number(f"x.{k}", base[who][k])) if base[who][k] is not None else "-"
                        for who in ("strategy", "benchmark"))] for k, ko in METRIC]
    yearly = [[y, pct(a), pct(b), f"{(a - b) * 100:+.1f}%p"] for y, (a, b) in base["yearly"].items()]
    gates = [[e(NAMES.get(g.gate, g.gate)), OUTCOME[g.outcome], e(gate_line(g.gate, g.value, g.threshold, g.detail))] for g in report.gates]
    when = {"blind": "결과를 보기 전에 나온 반박", "informed": "결과를 본 뒤에 나온 반박"}
    rebuttals = [[f'{e(r.claim)}<br><span class="meta">{e(WEAKNESS_KO.get(r.weakness, r.weakness))} · {when[r.stage]}</span>',
                  STATUS[r.status], e(r.finding or "")] for r in report.rebuttals]
    checked = [[e(CATALOG[k][1]) if k in CATALOG else e(k), "– 알 수 없음" if c.get("moot") else "△ 의심스러움" if c["suspicious"] else "✓ 문제 없음",
                e(check_line(c)) + (f'<br><span class="meta">{MOOT}</span>' if c.get("moot") else "")]
               for k, c in checks.items()]
    lis = lambda items: "".join(f"<li>{e(x)}</li>" for x in items)  # noqa: E731
    v = report.versions
    note = f"<h2>실행 중 기록된 문제</h2><ul>{lis(failures)}</ul>" if failures else ""
    data = json.dumps(result["equity"], ensure_ascii=False).replace("<", "\\u003c")
    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{e(spec.name)} 판결 보고서</title>
<style>{CSS}</style></head><body><main>
<p class="meta">ARBITER 판결 보고서{" 초안 · 봉인 구간(2026년)은 아직 열지 않음" if report.draft else " · 봉인 구간(2026년)까지 봄"}</p>
<h1>{e(spec.name)}: {VERDICT[report.verdict]}</h1><p>{e(report.headline)}</p>
<p class="meta">{e(report.data_note)} · 확인 구간 {result["start"]}~{result["end"]} · 이 계열을 시험한 횟수 {report.trial_count}번</p>
<h2>왜 이런 판정이 나왔나</h2><ul>{lis(report.reasons)}</ul>
<h2>누적 수익 (비용을 뺀 값)</h2>{_chart(result["equity"])}
<h2>성과</h2>{_table(["지표", "전략", "비교 기준"], metric, (1, 2))}
{_table(["연도", "전략", "비교 기준", "차이"], yearly, (1, 2, 3))}
<h2>관문</h2>{_table(["관문", "결과", "내용"], gates, one_line=(0, 1))}
<h2>가장 강한 반박</h2><p>{e(report.strongest_rebuttal)}</p>
{_table(["반박", "결과", "확인한 내용"], rebuttals, one_line=(1,)) if rebuttals else "<p>나온 반박이 없다.</p>"}
<h2>더 돌린 검사</h2>{_table(["묻는 것", "결과", "숫자"], checked, one_line=(1,))}
<h2>판정이 뒤집힐 수 있는 조건</h2><ul>{lis(report.flip_conditions)}</ul>
<h2>검증한 규칙</h2><p>처음 적은 말: "{e(spec.original_text)}"</p><ul>{lis(spec.interpretations)}</ul>
<pre>{e(json.dumps(spec.rule.model_dump(mode="json"), ensure_ascii=False, indent=1))}</pre>
<h2>알아 둘 점</h2><ul><li>과거 성과는 앞으로의 수익을 보장하지 않으며, 매매를 권하는 글이 아니다.</li>
<li>주식의 현금 배당은 넣지 않았다. 수수료와 슬리피지는 가정한 값이고, 남는 현금에는 이자를 주지 않았다.</li>
<li>상장폐지된 종목은 마지막 종가로 정리한 것으로 계산했다({base["delisted_exits"]}건).</li></ul>{note}
<p class="meta">시세 출처: 금융위원회, 공공데이터포털. 금리 출처: 한국은행.<br>코드 {e(v.code)} · 모델 {e(v.model)} · 자료 {e(v.data)} · 관문 {v.gates}판 ·
구간 {v.segments}판 · 비용 {v.costs}판</p>
</main><script type="application/json" id="eq">{data}</script><script>{SCRIPT}</script></body></html>
"""
