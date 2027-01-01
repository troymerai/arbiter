"""명세를 받아 검증 흐름을 돌리고, 보고서 초안을 파일로 남긴다."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from arbiter.agents.backtester import SegmentBacktester
from arbiter.agents.graph import PROMPTS, Flow, check_line, check_state, start_state
from arbiter.contracts import BacktestResult, StrategySpec, VerdictReport
from arbiter.family import with_family
from arbiter.jobs.report_page import make_page, render
from arbiter.jobs.trials import TrialLedger
from arbiter.llm.tracing import tracer
from arbiter.market.store import load_clean
from arbiter.settings import DATA, load_config, pg_dsn

REPORTS = DATA / "reports"
MAKES_RULES = ("explore", "interpret", "factors", "rule_shapes")  # 규칙을 만들기만 하고 판결에는 닿지 않는 것


def kind_of(spec: StrategySpec) -> str:
    return "stock" if spec.universe.kind == "kr_stock_top_cap" else "etf"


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
    spec = with_family(spec)
    tester = SegmentBacktester(load_clean(kind_of(spec)))
    count = ledger.count_with(spec, tester.name)
    result = tester.evaluate(spec, count)
    ledger.record(spec, result)
    base = result.runs["base"]
    lines = [f"{spec.name} ({result.result_id}) {result.start}~{result.end} 시도 {count}번",
             f"  연수익 {base.strategy.cagr:+.1%} 기준 {base.benchmark.cagr:+.1%} 초과 {base.excess_cagr:+.1%}p "
             f"샤프 {base.strategy.sharpe:.2f} 최대낙폭 {base.strategy.max_drawdown:.1%} 매매 {base.trades}"]
    return "\n".join(lines + [f"  {g.outcome:<7}{g.gate}: {g.detail}" for g in result.gates])


def run_flow(flow: Flow, spec: StrategySpec, run_id: str, trials: int, checkpointer, method: str = "",
             stage: Callable[[str], object] = lambda name: None) -> dict:
    """같은 run_id의 멈춘 검증이 있으면 이어서 하고, 끝난 것이 있으면 그 결과를, 없으면 처음부터 한다.

    단계를 시작할 때마다 stage(단계 이름)를 부른다.
    """
    tracer()
    graph = flow.build(checkpointer)
    config = {"configurable": {"thread_id": run_id}}
    begin: dict | None = start_state(run_id, spec, trials, method)
    if checkpointer is not None:
        saved = graph.get_state(config)
        if saved.next:
            begin = None
        elif "report" in saved.values:  # 이미 끝난 검증이다
            return saved.values
    out: dict = {}
    for mode, chunk in graph.stream(begin, config, stream_mode=["tasks", "values"]):
        if mode == "values":
            out = chunk
        elif "input" in chunk:  # 끝날 때도 한 번 오는데, 그때는 input이 없다
            stage(chunk["name"])
    return out


def prompts_mark() -> str:
    """판결에 닿는 지시문, 에이전트 코드, 설정의 지문. 바뀌면 새 검증으로 친다."""
    files = [p for p in [*sorted(PROMPTS.glob("*.md")), *sorted(PROMPTS.parent.glob("*.py"))]
             if not p.name.startswith(MAKES_RULES)]
    cfg = load_config("agents.yaml")
    cfg = cfg | {"agents": {k: v for k, v in cfg["agents"].items() if k not in MAKES_RULES}}
    text = "".join(p.read_text(encoding="utf-8") for p in files) + json.dumps(cfg, sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()[:4]


SLIPS = [  # 모델이 자주 틀리는 말. 앞의 둘은 뜻이 반대가 되고, 뒤의 것은 조사와 맞춤법이다
    (r"우연(?:일)? 확률", "우연이 아닐 확률"), (r"-(\d[\d.,]*%p?) (?=낮|적[었어은게]|뒤[졌처진]|덜 )", r"\1 "),
    (r"체은 ", "체는 "), (r"체이 ", "체가 "), (r"체을 ", "체를 "),
    (r"출렁림", "출렁임"), (r"출렁른다", "출렁인다")]


def last_look(report: dict, checks: dict) -> dict:
    """모델이 쓴 글을 저장하기 전에 코드가 마지막으로 고친다. 글이 잘려 끝맺지 못한 확인은 검사 결과로 바꾼다."""
    def say(text: str) -> str:
        for wrong, right in SLIPS:
            text = re.sub(wrong, right, text)
        return text

    def finding(r: dict) -> str:
        text, c = say(r["finding"]), checks.get(r["check"])
        cut = text and not re.search(r"[다요][.\"')]*$", text) and not text.startswith("검사 결과가")
        return f"검사 결과가 {check_state(c)}으로 나왔다. {check_line(c)}" if cut and c else text

    return report | {"headline": say(report["headline"]), "reasons": [say(x) for x in report["reasons"]],
                     "strongest_rebuttal": say(report["strongest_rebuttal"]),
                     "rebuttals": [r | {"claim": say(r["claim"]), "finding": finding(r)} for r in report["rebuttals"]]}


def sample_first(report: dict, result: dict) -> dict:
    """매매가 모자라 보류했으면 그 까닭을 맨 앞에 코드가 적는다. 다른 관문에서 떨어졌는데 왜 기각이 아닌지 알게 한다."""
    sample = next(g for g in report["gates"] if g["gate"] == "min_sample")
    if sample["outcome"] != "hold":
        return report
    needs = load_config("gates.v1.yaml")["gates"]["min_sample"]
    few = f"매매가 {sample['value']:.0f}건뿐이라" if sample["value"] < needs["min_trades"] else "매매가 난 해가 모자라"
    gap = round(result["runs"]["base"]["excess_cagr"] * 100, 1)
    so_far = f"비교 기준보다 연 {abs(gap)}%p {'더' if gap > 0 else '덜'} 벌었다" if gap else "비교 기준과 똑같이 벌었다"
    why = (f"{sample['detail'].removesuffix('에서 발생')}로는 자료가 모자란다. 매매 {needs['min_trades']}건과 "
           f"{needs['min_years']}개 연도를 채우지 못하면, 다른 관문에서 떨어져도 기각하지 않고 판단을 미룬다. "
           "좋다고도 나쁘다고도 말할 수 없기 때문이다.")
    return report | {"headline": f"{few} 판단을 보류한다. 지금까지는 {so_far}.", "reasons": [why, *report["reasons"]]}


def save(out: dict, folder: Path = REPORTS) -> Path:
    report = VerdictReport.model_validate(out["report"])
    folder.mkdir(parents=True, exist_ok=True)
    stem = folder / report.report_id
    page, failures = make_page(report, out["result"], out["checks"]), out.get("failures", [])
    run = {"checks": out["checks"], "design": out.get("design", []), "failures": failures}
    for suffix, data in ((".json", out["report"]), (".result.json", out["result"]), (".run.json", run),
                         (".page.json", page.model_dump(mode="json"))):
        stem.with_suffix(suffix).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    html = stem.with_suffix(".html")
    html.write_text(render(page, failures), encoding="utf-8")
    return html


class Verifier:
    """켜 둔 모델과 읽어 둔 시세로 검증을 하나씩 돌린다. 명령줄과 대기열이 같이 쓴다."""

    def __init__(self, llm, ledger: TrialLedger, saver, load=load_clean):
        self.llm, self.ledger, self.saver, self.load = llm, ledger, saver, load
        self.testers: dict[str, SegmentBacktester] = {}

    def __call__(self, spec: StrategySpec, run_id: str, stage: Callable[[str], object] = lambda name: None) -> dict:
        spec = with_family(spec)
        kind = kind_of(spec)
        if kind not in self.testers:
            self.testers[kind] = SegmentBacktester(self.load(kind))
        tester = self.testers[kind]
        count = self.ledger.count_with(spec, tester.name)
        out = run_flow(Flow(self.llm, tester), spec, run_id, count, self.saver, stage=stage)
        self.ledger.record(spec, BacktestResult.model_validate(out["result"]))
        return out | {"report": sample_first(last_look(out["report"], out["checks"]), out["result"])}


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
