"""탐색 에이전트를 돌린다. 규칙을 하나씩 내게 하고, 셈과 기록과 멈춤은 모두 코드가 한다.

- 에이전트가 보는 것은 탐색 구간(2020~2021)의 숫자와, 확인 구간을 넘었는지와 못 넘은 관문의 이름뿐이다.
- 돌린 규칙은 실패까지 explore_log와 trial_ledger에 남는다. 확인 구간의 시도 횟수에는 탐색이 본 것을 모두 넣는다.
- 회원의 일감이 들어오면 모델을 끄고 비켜 준다.
"""

from __future__ import annotations

import datetime as dt
import time
from collections.abc import Callable

from psycopg.types.json import Jsonb

from arbiter.agents.backtester import SegmentBacktester
from arbiter.agents.explorer import propose_idea
from arbiter.agents.graph import ExploreView
from arbiter.agents.rule_shapes import Idea
from arbiter.beats import beat
from arbiter.contracts import BacktestResult, GateOutcome, StrategySpec
from arbiter.engine.evaluate import decide
from arbiter.family import FAMILY_KO, with_family
from arbiter.jobs.trials import TrialLedger
from arbiter.jobs.verify import REPORTS, kind_of
from arbiter.llm.client import LLM, LLMFailure, Trace
from arbiter.market.store import Market, load_clean, load_dev
from arbiter.rule_text import describe, outside
from arbiter.settings import load_config

KST = dt.timezone(dt.timedelta(hours=9))
SEEN = "탐색 에이전트가 2020~2021년 성과를 보며 만들었다. 2022년 이후는 통과 여부와 못 넘은 관문의 이름만 봤다."
BUSY = """SELECT EXISTS (SELECT 1 FROM verify_queue WHERE status IN ('queued', 'running'))
            OR EXISTS (SELECT 1 FROM drafts WHERE status IN ('queued', 'running'))"""


def someone_waits(conn) -> bool:
    return conn.execute(BUSY).fetchone()[0]


def found_this_quarter(conn) -> int:
    return conn.execute("""SELECT count(*) FROM explore_log WHERE outcome = 'candidate'
        AND created_at >= date_trunc('quarter', now() AT TIME ZONE 'Asia/Seoul') AT TIME ZONE 'Asia/Seoul'""").fetchone()[0]


def make_spec(idea: Idea) -> StrategySpec:
    return with_family(StrategySpec(
        name=outside(idea.name), family="none", source="explorer", original_text=outside(idea.reason),
        universe=idea.universe, rule=idea.rule, interpretations=[SEEN],
        rule_fixed_on=dt.datetime.now(KST).date(), tuned_on_past_results=False))


def dev_numbers(result: BacktestResult) -> dict:
    if result.segment != "dev":
        raise ValueError("에이전트에게는 탐색 구간의 숫자만 보여 준다")
    base = result.runs["base"]
    return {"excess_cagr": base.excess_cagr, "excess_cagr_cost_x2": result.runs["cost_x2"].excess_cagr,
            "trades": base.trades, "sharpe": base.strategy.sharpe, "max_drawdown": base.strategy.max_drawdown,
            "yearly": {y: a - b for y, (a, b) in base.yearly.items()},
            "neighbors": next(g.value for g in result.gates if g.gate == "param_neighbors")}


class Explorer:
    def __init__(self, ledger: TrialLedger, load_early: Callable[[str], Market] = load_dev,
                 load_all: Callable[[str], Market] = load_clean):
        self.ledger, self.conn, self.cfg = ledger, ledger.conn, load_config("explore.yaml")
        self.load = {"dev": load_early, "confirm": load_all}
        self.testers: dict[tuple[str, str], SegmentBacktester] = {}

    def tester(self, segment: str, spec: StrategySpec) -> SegmentBacktester:
        key = (segment, kind_of(spec))
        if key not in self.testers:
            self.testers[key] = SegmentBacktester(self.load[segment](key[1]), segment)
        return self.testers[key]

    def view(self) -> ExploreView:
        """에이전트에게 보여 줄 것. 확인 구간의 숫자는 여기에 들어갈 칸이 없다."""
        rows = self.conn.execute("SELECT spec, outcome, dev, failed FROM explore_log WHERE dev IS NOT NULL "
                                 "ORDER BY id DESC LIMIT %s", (self.cfg["shown_tries"],)).fetchall()
        tried = self.conn.execute("SELECT family, count(DISTINCT rule_hash) FROM trial_ledger GROUP BY family").fetchall()
        return ExploreView(
            tries=[{"rule": describe(StrategySpec.model_validate(spec))[:-1], "dev": dev, "outcome": outcome,
                    "failed": failed} for spec, outcome, dev, failed in reversed(rows)],
            families={FAMILY_KO.get(f, f): n for f, n in tried})

    def run_one(self, segment: str, spec: StrategySpec) -> BacktestResult:
        tester = self.tester(segment, spec)
        result = tester.evaluate(spec, self.ledger.count_with(spec, segment))
        self.ledger.record(spec, result)
        return result

    def write(self, run_id: str, idea: Idea, spec: StrategySpec, outcome: str, dev: dict | None = None,
              failed: list[str] | None = None) -> str:
        self.conn.execute(
            "INSERT INTO explore_log (run_id, name, reason, rule_hash, family, spec, outcome, dev, failed) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (run_id, spec.name, idea.reason, spec.rule_hash(), spec.family, Jsonb(spec.model_dump(mode="json")), outcome,
             Jsonb(dev) if dev else None, failed))
        return outcome

    def try_one(self, llm: LLM, run_id: str) -> tuple[str, StrategySpec]:
        """규칙 하나를 받아 끝까지 본다. 결과와 규칙을 돌려준다."""
        idea = propose_idea(llm, self.view(), Trace(run_id))
        spec = make_spec(idea)
        if self.conn.execute("SELECT 1 FROM trial_ledger WHERE rule_hash = %s LIMIT 1", (spec.rule_hash(),)).fetchone():
            return self.write(run_id, idea, spec, "repeat"), spec
        early = self.run_one("dev", spec)
        dev, by = dev_numbers(early), {g.gate: g.outcome for g in early.gates}
        good = by["after_cost"] == by["param_neighbors"] == GateOutcome.passed
        if not good or dev["trades"] < self.cfg["min_dev_trades"]:
            return self.write(run_id, idea, spec, "dev_fail", dev), spec
        late = self.run_one("confirm", spec)
        failed = [g.gate for g in late.gates if g.outcome != GateOutcome.passed]
        outcome = "candidate" if decide(late.gates) == "pass" else "confirm_fail"
        return self.write(run_id, idea, spec, outcome, dev, failed), spec


def unreported(conn) -> list[StrategySpec]:
    """후보로 뽑혔는데 아직 보고서가 없는 규칙. 보고서를 쓰다가 멈춘 것도 여기서 다시 잡는다."""
    rows = conn.execute("SELECT spec FROM explore_log WHERE outcome = 'candidate' ORDER BY id").fetchall()
    specs = [StrategySpec.model_validate(r[0]) for r in rows]
    return [s for s in specs if not (REPORTS / f"vr-{report_run(s)}.page.json").exists()]


def report_run(spec: StrategySpec) -> str:
    return f"explore-{spec.rule_hash()[:8]}"


def explore_forever(ideas: int | None = None, hours: float = 8) -> dict[str, int]:
    """정한 수나 시간을 채울 때까지 돌린다. 후보가 나오면 곧바로 다른 전략과 똑같이 검증해 보고서를 만든다."""
    from arbiter.jobs.verify import Verifier, pg_checkpointer, save
    from arbiter.llm.server import TURN, GpuBusy, running
    from arbiter.notify import notify

    run_id, end = f"explore-{dt.datetime.now(KST):%Y%m%d-%H%M}", time.monotonic() + hours * 3600
    counts: dict[str, int] = {}
    with TrialLedger() as ledger:
        explorer = Explorer(ledger)
        left, wrong, cfg = ideas or explorer.cfg["ideas_per_run"], 0, explorer.cfg

        def more() -> bool:
            return (left > 0 and wrong < cfg["max_wrong_in_a_row"] and time.monotonic() < end
                    and found_this_quarter(ledger.conn) < cfg["per_quarter"])

        def give_way() -> bool:
            """맡긴 검증이 있거나 Tracer가 GPU를 기다리면 비켜 준다."""
            return someone_waits(ledger.conn) or TURN.wanted()

        while more() or unreported(ledger.conn):
            if give_way():
                time.sleep(cfg["busy_wait_seconds"])
                continue
            try:
                with running() as llm, pg_checkpointer() as saver:
                    verifier = Verifier(llm, ledger, saver)
                    while not give_way():
                        for spec in unreported(ledger.conn):
                            save(verifier(spec, report_run(spec)))
                        if not more():
                            break
                        try:
                            outcome, spec = explorer.try_one(llm, run_id)
                            wrong = 0
                        except LLMFailure as exc:
                            outcome, spec, wrong = "no_idea", None, wrong + 1
                            print(exc, flush=True)
                        left -= 1
                        counts[outcome] = counts.get(outcome, 0) + 1
                        print(f"{dt.datetime.now(KST):%H:%M} {outcome}: {spec.name if spec else '-'}", flush=True)
            except GpuBusy as exc:
                print(exc, flush=True)
                time.sleep(cfg["busy_wait_seconds"])
    said = f"규칙 {sum(counts.values())}개를 시도해 후보 {counts.get('candidate', 0)}개를 찾았습니다."
    beat("explore", said)
    if counts:
        notify(f"탐색 에이전트가 {said}")
    return counts
