"""명세를 받아 검증 흐름을 돌리고, 보고서 초안을 파일로 남긴다."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from arbiter.agents.backtester import SegmentBacktester
from arbiter.agents.graph import PROMPTS, Flow, start_state
from arbiter.contracts import BacktestResult, StrategySpec, VerdictReport
from arbiter.jobs.report_html import render
from arbiter.jobs.trials import TrialLedger
from arbiter.llm.tracing import tracer
from arbiter.market.store import load_clean
from arbiter.settings import DATA, REPO, pg_dsn

REPORTS = DATA / "reports"


def kind_of(spec: StrategySpec) -> str:
    return "etf" if spec.universe.kind == "kr_etf" else "stock"


@contextmanager
def pg_checkpointer(dsn: str | None = None) -> Iterator:
    """단계마다 상태를 PostgreSQL에 저장한다. 꺼져도 멈춘 단계부터 잇는다."""
    from langgraph.checkpoint.postgres import PostgresSaver
    from psycopg import Connection
    from psycopg.rows import dict_row

    with Connection.connect(dsn or pg_dsn(), autocommit=True, prepare_threshold=0, row_factory=dict_row,
                            options="-c search_path=langgraph") as conn:
        saver = PostgresSaver(conn)
        saver.setup()
        yield saver


def numbers_only(spec: StrategySpec, ledger: TrialLedger) -> str:
    tester = SegmentBacktester(load_clean(kind_of(spec)))
    count = ledger.count_with(spec, tester.name)
    result = tester.evaluate(spec, count)
    ledger.record(spec, result)
    base = result.runs["base"]
    lines = [f"{spec.name} ({result.result_id}) {result.start}~{result.end} 시도 {count}번",
             f"  연수익 {base.strategy.cagr:+.1%} 기준 {base.benchmark.cagr:+.1%} 초과 {base.excess_cagr:+.1%}p "
             f"샤프 {base.strategy.sharpe:.2f} 최대낙폭 {base.strategy.max_drawdown:.1%} 매매 {base.trades}"]
    return "\n".join(lines + [f"  {g.outcome:<7}{g.gate}: {g.detail}" for g in result.gates])


def run_flow(flow: Flow, spec: StrategySpec, run_id: str, trials: int, checkpointer, method: str = "") -> dict:
    """같은 run_id의 멈춘 검증이 있으면 이어서 하고, 끝난 것이 있으면 그 결과를, 없으면 처음부터 한다."""
    tracer()
    graph = flow.build(checkpointer)
    config = {"configurable": {"thread_id": run_id}}
    if checkpointer is not None:
        saved = graph.get_state(config)
        if saved.next:
            return graph.invoke(None, config)
        if "report" in saved.values:  # 이미 끝난 검증이다
            return saved.values
    return graph.invoke(start_state(run_id, spec, trials, method), config)


def prompts_mark() -> str:
    """지시문, 에이전트 코드, 설정의 지문. 바뀌면 새 검증으로 친다."""
    files = [*sorted(PROMPTS.glob("*.md")), *sorted(PROMPTS.parent.glob("*.py")), REPO / "config/agents.yaml"]
    text = "".join(p.read_text(encoding="utf-8") for p in files)
    return hashlib.sha256(text.encode()).hexdigest()[:4]


def save(out: dict, folder: Path = REPORTS) -> Path:
    report = VerdictReport.model_validate(out["report"])
    folder.mkdir(parents=True, exist_ok=True)
    stem = folder / report.report_id
    run = {"checks": out["checks"], "design": out.get("design", []), "failures": out.get("failures", [])}
    for suffix, data in ((".json", out["report"]), (".result.json", out["result"]), (".run.json", run)):
        stem.with_suffix(suffix).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    page = stem.with_suffix(".html")
    page.write_text(render(report, out["result"], out["checks"], out.get("failures", [])), encoding="utf-8")
    return page


class Verifier:
    """켜 둔 모델과 읽어 둔 시세로 검증을 하나씩 돌린다. 명령줄과 대기열이 같이 쓴다."""

    def __init__(self, llm, ledger: TrialLedger, saver, load=load_clean):
        self.llm, self.ledger, self.saver, self.load = llm, ledger, saver, load
        self.testers: dict[str, SegmentBacktester] = {}

    def __call__(self, spec: StrategySpec, run_id: str) -> dict:
        kind = kind_of(spec)
        if kind not in self.testers:
            self.testers[kind] = SegmentBacktester(self.load(kind))
        tester = self.testers[kind]
        count = self.ledger.count_with(spec, tester.name)
        out = run_flow(Flow(self.llm, tester), spec, run_id, count, self.saver)
        self.ledger.record(spec, BacktestResult.model_validate(out["result"]))
        return out


def verify_specs(specs: list[StrategySpec], model: str | None = None) -> list[Path]:
    from arbiter.llm.server import running

    pages = []
    with running(model) as llm, pg_checkpointer() as saver, TrialLedger() as ledger:
        verify = Verifier(llm, ledger, saver)
        for spec in specs:
            run_id = "-".join([f"{dt.date.today():%Y%m%d}", spec.family, f"v{spec.version}", spec.rule_hash()[:6],
                               llm.model, prompts_mark()])
            out = verify(spec, run_id)
            pages.append(save(out))
            print(f"{spec.name}: {out['report']['verdict']}", flush=True)
    return pages
