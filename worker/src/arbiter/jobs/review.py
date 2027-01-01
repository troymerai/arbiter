"""분기 재심사. 1월, 4월, 7월, 10월의 첫 거래일이 지나면 모든 전략의 관문을 새 자료까지 넣어 다시 계산한다.

- 계산은 코드가 한다. 판정이 달라진 전략만 에이전트가 다시 반박한다.
- 통과로 바꾸려면 첫 판결 뒤 자료가 1년 넘게 쌓이고, 그 기간에도 비교 기준보다 더 벌었어야 한다.
- 통과하지 못한 전략의 재심사는 시도 횟수에 더한다. 통과한 전략을 다시 보는 것은 더하지 않는다.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable

from psycopg.types.json import Jsonb

from arbiter.agents.backtester import SegmentBacktester
from arbiter.agents.flip import flip_conditions
from arbiter.agents.graph import VERDICT_KO
from arbiter.contracts import BacktestResult, VerdictReport
from arbiter.engine.costs import Costs
from arbiter.engine.evaluate import _bounds, decide
from arbiter.engine.panel import build_panel
from arbiter.engine.simulate import simulate
from arbiter.jobs.portfolio import Judged
from arbiter.jobs.report_page import make_page
from arbiter.jobs.trials import TrialLedger
from arbiter.market.clean import segment
from arbiter.market.store import Market
from arbiter.rule_text import josa
from arbiter.settings import load_config

KEPT = ("rebuttals_resolved", "tuned_rule", "sealed")  # 다시 계산하지 않고 앞 판결의 것을 그대로 두는 관문


def quarter_start(day: dt.date, months: list[int]) -> dt.date:
    """그날이 속한 재심사 기간의 첫날."""
    return max(d for y in (day.year - 1, day.year) for m in months if (d := dt.date(y, m, 1)) <= day)


def due(judged: list[Judged], today: dt.date) -> list[Judged]:
    begin = quarter_start(today, load_config("portfolio.yaml")["review_months"])
    return [j for j in judged if j.last_on < begin]


def fresh_excess(j: Judged, market: Market, end: dt.date) -> tuple[int, float]:
    """첫 판결 뒤에 쌓인 날수와, 그 기간의 초과 수익률."""
    panel = build_panel(market, j.spec.universe, end)
    if panel.dates[-1] <= j.first_on:
        return 0, 0.0
    first, last = _bounds(panel, j.first_on + dt.timedelta(1), end)
    mine, bench = (simulate(panel, rule, Costs.load(), first, last).equity[-1] for rule in (j.spec.rule, None))
    return (panel.dates[last] - j.first_on).days, float(mine - bench)


def review_one(j: Judged, market: Market, end: dt.date, ledger: TrialLedger,
               argue: Callable[[Judged, SegmentBacktester, int], dict] | None = None) -> dict:
    """돌려주는 값은 검증과 같은 모양이다: report, result, checks."""
    was = j.verdict
    tester = SegmentBacktester(market, "review", segment("confirm")[0], end)
    trials = ledger.count_with(j.spec, "confirm") + ledger.count_reviews(j.spec.family) + (was != "pass")
    result = tester.evaluate(j.spec, trials)
    if was != "pass":
        ledger.record(j.spec, result)
    old = VerdictReport.model_validate(j.report)
    (days, fresh), need = fresh_excess(j, market, end), load_config("portfolio.yaml")["promote_days"]
    # 과거 성과를 보며 고친 규칙도 그 뒤 자료가 1년 쌓이면 다른 전략과 똑같이 본다
    gates = [*result.gates, *(g for g in old.gates if g.gate in KEPT and not (g.gate == "tuned_rule" and days >= need))]
    now = decide(gates)
    lines = [f"{result.start}부터 {result.end}까지로 관문을 다시 계산했다.",
             f"첫 판결 뒤 {days}일 동안 비교 기준보다 {abs(fresh) * 100:.1f}%p {'더' if fresh > 0 else '덜'} 벌었다."]
    if now == "pass" and was != "pass" and (days < need or fresh <= 0):
        now = was
        lines.append("관문은 모두 넘었지만 판정을 통과로 바꾸지 않는다. 첫 판결 뒤 자료가 1년 넘게 쌓이고, "
                     "그 기간에도 비교 기준보다 더 벌었어야 한다.")
    checks: dict = {}
    if now != was and argue is not None:
        out = argue(j, tester, trials)
        report, checks = VerdictReport.model_validate(out["report"]), out["checks"]
        if now != "pass" and report.verdict == "pass":  # 에이전트는 판정을 올릴 수 없다
            report = report.model_copy(update={"verdict": now})
    else:
        changed = f"{VERDICT_KO[was]}에서 {josa(VERDICT_KO[now], '으로', '로')} 바뀌었다"
        said = f"그대로 {VERDICT_KO[now]}이다" if now == was else changed
        report = old.model_copy(update={
            "headline": f"다시 심사했다. 판정은 {said}.", "gates": gates,
            "flip_conditions": flip_conditions(now, gates, old.rebuttals), "verdict": now})
    report = report.model_copy(update={
        "report_id": f"{old.report_id.split('-review-')[0]}-review-{end:%Y%m%d}", "draft": old.draft, "trial_count": trials,
        "result_ids": [result.result_id], "reasons": [*lines, *(report.reasons if checks else [])]})
    return {"report": VerdictReport.model_validate(report.model_dump()).model_dump(mode="json"),
            "result": result.model_dump(mode="json"), "checks": checks}


def record(conn, j: Judged, out: dict) -> None:
    report = VerdictReport.model_validate(out["report"])
    page = make_page(report, BacktestResult.model_validate(out["result"]), out["checks"]).model_dump(mode="json")
    conn.execute(
        "INSERT INTO verdict_ledger (queue_id, strategy_id, rule_hash, family, verdict, draft, report, result, page, kind) "
        "VALUES ((SELECT max(id) FROM verify_queue WHERE strategy_id = %s), %s, %s, %s, %s, %s, %s, %s, %s, 'review')",
        (j.strategy_id, j.strategy_id, report.spec.rule_hash(), report.spec.family, report.verdict, report.draft,
         Jsonb(out["report"]), Jsonb(out["result"]), Jsonb(page)))
