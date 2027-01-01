"""봉인 구간을 열어 초안의 판정을 확정한다. 초안을 읽은 사람이 시킬 때만, 전략 버전마다 한 번이다."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from psycopg.types.json import Jsonb

from arbiter.agents.backtester import SegmentBacktester
from arbiter.agents.flip import flip_conditions
from arbiter.contracts import FUNDAMENTAL, INVESTOR, BacktestResult, GateOutcome, GateResult, VerdictReport
from arbiter.engine.evaluate import decide
from arbiter.jobs.report_page import make_page
from arbiter.jobs.verify import kind_of, save
from arbiter.market.clean import segment
from arbiter.market.store import open_sealed
from arbiter.settings import DATA, load_config

PER_QUARTER = 3  # 한 분기에 봉인 구간을 볼 수 있는 후보 수 (개발 계획 5판)
SEAL_LEDGER = DATA / "seal_ledger"


class NotAllowed(PermissionError):
    pass


def check_allowed(report: VerdictReport, ledger: Path = SEAL_LEDGER, today: dt.date | None = None) -> None:
    """봉인 구간은 한 번 열면 되돌릴 수 없으므로, 열어도 되는지 먼저 본다."""
    today = today or dt.datetime.now(dt.UTC).date()
    if not report.draft:
        raise NotAllowed("이미 봉인 구간까지 본 보고서입니다")
    if report.verdict == "reject":
        raise NotAllowed("기각된 전략은 봉인 구간을 봐도 판정이 바뀌지 않으므로 열지 않습니다")
    if report.spec.tuned_on_past_results:
        raise NotAllowed("과거 성과를 보며 고친 전략은 봉인 구간도 이미 본 것으로 칩니다")
    if report.spec.factors() & FUNDAMENTAL:
        raise NotAllowed("재무 값을 쓰는 전략은 2026년에 나온 공시를 받은 뒤에 열 수 있습니다")
    if report.spec.factors() & (INVESTOR | {"sector_strength"}):
        raise NotAllowed("수급이나 업종을 쓰는 전략은 2026년 수급을 받은 뒤에 열 수 있습니다")
    if (ledger / f"{report.spec.rule_hash()}.json").exists():
        raise NotAllowed("이 규칙은 이미 봉인 구간을 한 번 열었습니다")
    opened = [dt.datetime.fromisoformat(json.loads(p.read_text(encoding="utf-8"))["opened_at"]).date()
              for p in ledger.glob("*.json")] if ledger.exists() else []
    if sum((d.year, (d.month - 1) // 3) == (today.year, (today.month - 1) // 3) for d in opened) >= PER_QUARTER:
        raise NotAllowed(f"이번 분기에 이미 {PER_QUARTER}개를 열었습니다")


def finalize(report: VerdictReport, **folders) -> tuple[VerdictReport, BacktestResult]:
    """봉인 구간에서 초과 성과의 방향이 유지되는지만 본다. 문장도 코드가 쓴다."""
    check_allowed(report, folders.get("ledger", SEAL_LEDGER))
    market = open_sealed(report.spec.rule_hash(), stage="verdict", kind=kind_of(report.spec), **folders)
    tester = SegmentBacktester(market, "sealed", segment("sealed")[0], market.prices["date"].max())
    result = tester.evaluate(report.spec, report.trial_count)
    excess, floor = result.runs["base"].excess_cagr, load_config("gates.v1.yaml")["gates"]["sealed"]["min_excess_cagr"]
    ok, span = excess > floor, f"봉인 구간({result.start}~{result.end})"
    gate = GateResult(gate="sealed", outcome=GateOutcome.passed if ok else GateOutcome.rejected, value=excess,
                      threshold=floor, detail=f"{span}의 연 초과 성과 {excess * 100:+.1f}%p")
    gates = [gate if g.gate == "sealed" else g for g in report.gates]
    line = f"{span}에서도 비교 기준보다 연 {excess * 100:.1f}%p 더 벌었다. 짧은 기간이라 약한 증거다." if ok else \
        f"{span}에서 비교 기준보다 연 {-excess * 100:.1f}%p 덜 벌어 앞선 성과가 이어지지 않았다."
    verdict = decide(gates)
    done = report.model_copy(update={
        "report_id": f"{report.report_id}-final", "draft": False, "verdict": verdict, "gates": gates,
        "headline": report.headline if verdict == report.verdict else f"기각한다. {line}",
        "reasons": [line, *report.reasons], "flip_conditions": flip_conditions(verdict, gates, report.rebuttals),
        "result_ids": [*report.result_ids, result.result_id]})
    return VerdictReport.model_validate(done.model_dump()), result


def finalize_file(draft: Path, conn=None, out: Path | None = None, **folders) -> Path:
    """초안 파일은 그대로 두고 -final 파일을 새로 만든다. 기록장에 초안이 있으면 확정한 줄을 더한다."""
    report = VerdictReport.model_validate(json.loads(draft.read_text(encoding="utf-8")))
    confirm, run = (json.loads(draft.with_suffix(s).read_text(encoding="utf-8")) for s in (".result.json", ".run.json"))
    done, sealed = finalize(report, **folders)
    folder = out or draft.parent
    data = done.model_dump(mode="json")
    page = save({"report": data, "result": confirm} | run, folder)
    (folder / f"{done.report_id}.sealed.json").write_text(sealed.model_dump_json(indent=1), encoding="utf-8")
    if conn is not None:
        conn.execute(
            "INSERT INTO verdict_ledger (queue_id, strategy_id, rule_hash, family, verdict, draft, report, result, page) "
            "SELECT queue_id, strategy_id, rule_hash, family, %s, false, %s, %s, %s FROM verdict_ledger "
            "WHERE report ->> 'report_id' = %s AND draft ORDER BY id DESC LIMIT 1",
            (done.verdict, Jsonb(data), Jsonb(sealed.model_dump(mode="json")),
             Jsonb(make_page(done, confirm, run["checks"]).model_dump(mode="json")), report.report_id))
    return page
