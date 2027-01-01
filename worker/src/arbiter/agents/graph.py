"""검증 하나의 순서. 검증 설계 → 1차 반박(결과 없이) → 백테스트 → 2차 반박 ⇄ 추가 검사 → 판결.

각 에이전트가 볼 수 있는 것은 View로 정한다. LangGraph가 그 칸만 넘겨주므로,
1차 반박에는 백테스트 결과가, 2차 반박에는 봉인 구간이 들어갈 길이 없다.
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph

from arbiter.agents import report_text as rt
from arbiter.agents.backtester import Backtester
from arbiter.agents.flip import flip_conditions
from arbiter.agents.polish import honest_quotes, polish
from arbiter.agents.shapes import (
    DEFAULT_CHECK,
    ENGINE_PREVENTS,
    WEAKNESS_KO,
    BlindRebuttal,
    Design,
    InformedRebuttal,
    VerdictText,
)
from arbiter.contracts import BacktestResult, GateOutcome, GateResult, Rebuttal, StrategySpec, VerdictReport, Versions
from arbiter.engine.checks import CATALOG
from arbiter.engine.evaluate import decide
from arbiter.llm.client import LLM, LLMFailure, Trace, ask
from arbiter.settings import REPO, load_config

PROMPTS = Path(__file__).parent / "prompts"
VERDICT_KO = {"pass": "통과", "hold": "판단 보류", "reject": "기각"}
STATUS_KO = {"confirmed": "사실로 확인", "open": "아직 모름", "refuted": "아닌 것으로 확인"}
SOUNDS_LIKE = {"pass": re.compile(r"통과(?!하지|를? ?못|엔 못| 실패|선|율)"), "hold": re.compile(r"판단 ?보류"),
               "reject": re.compile(r"기각")}
MAX_DROPPED = 3  # 규칙을 어긴 문장이 이보다 많으면 빼지 않고 다시 쓰게 한다


def _merge(a: dict, b: dict) -> dict:
    return a | b


class State(TypedDict, total=False):
    run_id: str
    spec: dict
    method: str            # 제출한 사람이 적은 검증 방법. 없으면 엔진 규칙 그대로
    trial_count: int
    design: list[dict]
    blind: dict
    rebuttals: list[dict]
    result: dict
    checks: Annotated[dict, _merge]
    requested: list[str]
    rounds: int
    report: dict
    failures: Annotated[list[str], lambda a, b: a + b]


class DesignView(TypedDict):      # 백테스트 결과 없음
    run_id: str
    spec: dict
    method: str


class BlindView(TypedDict):       # 백테스트 결과와 시도 횟수 없음
    run_id: str
    spec: dict
    method: str


class BacktestView(TypedDict):
    spec: dict
    trial_count: int
    design: list[dict]
    rebuttals: list[dict]


class InformedView(TypedDict):    # 봉인 구간 없음
    run_id: str
    spec: dict
    method: str
    rebuttals: list[dict]
    result: dict
    checks: dict
    rounds: int


class CheckView(TypedDict):
    spec: dict
    requested: list[str]
    rounds: int


class VerdictView(TypedDict):
    run_id: str
    spec: dict
    rebuttals: list[dict]
    result: dict
    checks: dict
    trial_count: int


class ExploreView(TypedDict):     # 탐색 구간의 숫자만. 확인 구간은 넘었는지와 못 넘은 관문의 이름뿐이다
    tries: list[dict]             # rule, dev, outcome, failed
    families: dict[str, int]      # 계열마다 지금까지 해 본 규칙 수


@lru_cache
def prompt(name: str) -> str:
    return (PROMPTS / name).read_text(encoding="utf-8")


@lru_cache
def code_version() -> str:
    """마지막 커밋 번호. 커밋하지 않은 변경이 있으면 끝에 +를 붙인다."""
    def git(*args: str) -> str:
        return subprocess.run(["git", "--no-optional-locks", *args], cwd=REPO, capture_output=True, text=True).stdout.strip()

    try:
        head = git("rev-parse", "--short", "HEAD")
        return head + ("+" if git("status", "--porcelain") else "") if head else "uncommitted"
    except OSError:
        return "unknown"


OUR_METHOD = ("ARBITER 엔진이 위 규칙대로 돌린다. 기간 나누기 같은 추가 검사는 이 뒤에 코드가 돌리므로, "
              "아직 없다고 탓하지 않는다.")


def describe_spec(spec: dict, method: str = "") -> str:
    s = StrategySpec.model_validate(spec)
    rule = json.dumps(s.rule.model_dump(mode="json", exclude_defaults=False), ensure_ascii=False, indent=1)
    lines = [f"이름: {s.name}", f"원문: {s.original_text}", f"대상: {s.universe.kind}, {s.universe.count}종목",
             f"규칙:\n{rule}", "해석한 부분: " + ("; ".join(s.interpretations) or "없음"),
             f"과거 성과를 보며 규칙을 고쳤나: {'예' if s.tuned_on_past_results else '아니요'}",
             f"제출된 검증 방법: {method or OUR_METHOD}"]
    return "\n".join(lines)


def _check_list() -> str:
    return "\n".join(f"- {k}: {v[1]}" for k, v in CATALOG.items())


def number_table(result: dict, checks: dict) -> dict[str, float]:
    numbers = BacktestResult.model_validate(result).numbers()
    for c in checks.values():
        numbers |= {f"check.{c['name']}.{k}": v for k, v in c["numbers"].items()}
    return numbers


def _show_numbers(numbers: dict[str, float]) -> str:
    return "\n".join(f"- {k} = {rt.format_number(k, v)} ({rt.meaning(k)})" for k, v in numbers.items())


def _show_gates(result: dict) -> str:
    return "\n".join(f"- {g['gate']}: {g['outcome']} ({rt.gate_line(g['gate'], g['value'], g['threshold'], g['detail'])})"
                     for g in result["gates"])


MOOT = "기본 규칙부터 비교 기준보다 덜 벌어서, 이 검사로는 알 수 없다."


def only_a_label(headline: str, name: str) -> bool:
    """"기각"이나 "12-1 모멘텀 — 판결: 보류"처럼 이유가 없는 제목인가."""
    return len(re.findall(r"[가-힣]", re.sub("판결|판정|판단|보류|기각|통과", "", headline.replace(name, "")))) < 8


def check_state(c: dict) -> str:
    return "알 수 없음" if c.get("moot") else "의심스러움" if c["suspicious"] else "문제 없음"


def check_line(c: dict) -> str:
    return ", ".join(f"{rt.meaning(f'check.{c['name']}.{k}').split('.')[0]} {rt.format_number(f'x.{k}', v)}"
                     for k, v in c["numbers"].items())


def _show_checks(checks: dict) -> str:
    return "\n".join(f"- {c['name']} [{check_state(c)}]: {check_line(c)}"
                     for c in checks.values()) or "- 없음"


def settle(status: str, check: str | None, checks: dict, finding: str = "") -> str:
    """에이전트는 의심을 거둘 때 근거가 있어야 한다. 근거는 코드가 돌린 검사다."""
    if check in checks and checks[check].get("moot"):
        return "open"
    if status != "refuted":
        return status
    if check is None:  # 짝지은 검사가 없으면, 인용한 검사 가운데 의심스러운 것이 없어야 한다
        used = {k.split(".")[1] for k in rt.cited(finding) if k.startswith("check.")} & checks.keys()
        return "refuted" if used and not any(checks[k]["suspicious"] for k in used) else "open"
    if check not in checks or checks[check].get("moot"):
        return "open"
    return "confirmed" if checks[check]["suspicious"] else "refuted"


def pick_check(weakness: str, check: str | None) -> str | None:
    return check if check in CATALOG else DEFAULT_CHECK.get(weakness)


@dataclass
class Flow:
    llm: LLM
    backtester: Backtester
    trace_folder: Path | None = None
    cfg: dict = field(default_factory=lambda: load_config("agents.yaml"))

    def _ask(self, run_id: str, agent: str, user: str, shape, **fmt):
        a = self.cfg["agents"][agent]
        trace = Trace(run_id, self.trace_folder) if self.trace_folder else Trace(run_id)
        return ask(self.llm, trace, agent, prompt(a["prompt"]).format(**fmt), user, shape,
                   prompt_version=a["prompt"], effort=a["effort"], max_tokens=a["max_tokens"],
                   attempts=self.cfg["limits"]["json_attempts"])

    # ---- 단계

    def design(self, s: DesignView) -> dict:
        try:
            out = self._ask(s["run_id"], "design", describe_spec(s["spec"], s.get("method", "")), Design,
                            checks=_check_list())
        except LLMFailure as exc:
            return {"design": [{"check": "subperiods", "why": "기본 검사"}], "failures": [str(exc)]}
        good = [c.model_dump() for c in out.choices if c.check in CATALOG][:4]
        bad = [f"design: 목록에 없는 검사 {c.check}" for c in out.choices if c.check not in CATALOG]
        return {"design": good or [{"check": "subperiods", "why": "기본 검사"}], "failures": bad}

    def blind_rebuttal(self, s: BlindView) -> dict:
        try:
            out = self._ask(s["run_id"], "blind_rebuttal", describe_spec(s["spec"], s.get("method", "")),
                            BlindRebuttal, checks=_check_list(), market_rules=prompt("market_rules.md"),
                            weaknesses="\n".join(f"- {k}: {v}" for k, v in WEAKNESS_KO.items()))
        except LLMFailure as exc:
            return {"blind": {"defects": [], "concerns": []}, "rebuttals": [], "failures": [str(exc)]}
        notes = []
        if not s.get("method"):  # 우리 엔진으로 돌린다. 엔진이 막는 문제는 있을 수 없다
            wrong = [x.weakness.value for x in (*out.defects, *out.concerns) if x.weakness in ENGINE_PREVENTS]
            notes = [f"1차 반박: 엔진이 이미 막는 문제라 뺐다 ({WEAKNESS_KO[w]})" for w in wrong]
            out.defects = [d for d in out.defects if d.weakness not in ENGINE_PREVENTS]
            out.concerns = [c for c in out.concerns if c.weakness not in ENGINE_PREVENTS]
        allowed = rt.allowed_numbers(describe_spec(s["spec"], s.get("method", "")), _check_list(), prompt("market_rules.md"))

        def clean(text: str, weakness: str) -> str:
            """보고서에 그대로 실리는 글이다. 외국 단어나 근거 없는 숫자가 든 문장은 뺀다."""
            return rt.salvage(text, {}, allowed, WEAKNESS_KO[weakness])

        rows = [dict(rebuttal_id=f"b{i + 1}", stage="blind", weakness=d.weakness.value, claim=clean(d.evidence, d.weakness),
                     predicted_symptom="", check=None, status="open", finding="") for i, d in enumerate(out.defects)]
        rows += [dict(rebuttal_id=f"b{len(rows) + i + 1}", stage="blind", weakness=c.weakness.value,
                      claim=clean(c.claim, c.weakness),
                      predicted_symptom=c.predicted_symptom, check=pick_check(c.weakness.value, c.check),
                      status="open", finding="") for i, c in enumerate(out.concerns)]
        return {"blind": out.model_dump(mode="json"), "rebuttals": rows, "failures": notes}

    def backtest(self, s: BacktestView) -> dict:
        spec = StrategySpec.model_validate(s["spec"])
        result = self.backtester.evaluate(spec, s.get("trial_count", 1))
        names = [c["check"] for c in s["design"]] + [r["check"] for r in s["rebuttals"] if r["check"]]
        return {"result": result.model_dump(mode="json"), "checks": self._checks(spec, names), "rounds": 0}

    def _checks(self, spec: StrategySpec, names: list[str]) -> dict:
        return {k: dict(name=v.name, suspicious=bool(v.suspicious), summary=v.summary, numbers=v.numbers, moot=v.moot)
                for k, v in self.backtester.checks(spec, names).items()}

    def informed_rebuttal(self, s: InformedView) -> dict:
        numbers = number_table(s["result"], s["checks"])
        done = s["rounds"]
        left = self.cfg["limits"]["extra_check_rounds"] - done
        user = "\n\n".join([
            describe_spec(s["spec"], s.get("method", "")),
            "앞서 나온 반박:\n" + json.dumps([{k: r[k] for k in ("rebuttal_id", "weakness", "claim", "predicted_symptom",
                                                          "check", "status")} for r in s["rebuttals"]],
                                      ensure_ascii=False, indent=1),
            "관문:\n" + _show_gates(s["result"]), "돌린 검사:\n" + _show_checks(s["checks"]),
            "숫자 (ID = 값):\n" + _show_numbers(numbers), f"추가 검증을 요청할 수 있는 횟수: {left}번"])
        try:
            out = self._ask(s["run_id"], "informed_rebuttal", user, InformedRebuttal, checks=_check_list(),
                            market_rules=prompt("market_rules.md"),
                            weaknesses="\n".join(f"   - {k}: {v}" for k, v in WEAKNESS_KO.items()
                                                 if k not in ENGINE_PREVENTS))
        except LLMFailure as exc:
            return {"requested": [], "failures": [str(exc)]}
        found = {f.rebuttal_id: f for f in out.findings}
        spec_text = json.dumps(s["spec"], ensure_ascii=False)
        allowed, percents = rt.allowed_numbers(spec_text, user), rt.percent_only(spec_text, user)
        rows = []
        for r in s["rebuttals"]:
            f = found.get(r["rebuttal_id"])
            if not f and r["status"] == "open" and r["check"] in s["checks"]:  # 답을 빠뜨려도 검사는 돌았다
                c = s["checks"][r["check"]]
                rows.append(r | {"status": settle("refuted", r["check"], s["checks"]),
                                 "finding": MOOT if c.get("moot") else check_line(c)})
                continue
            status = settle(f.status, r["check"], s["checks"], f.finding) if f else r["status"]
            text = f.finding if f else r["finding"]
            if f:
                measured = check_line(s["checks"][r["check"]]) if r["check"] in s["checks"] else "원문은 호출 기록에 있다."
                text = rt.salvage(rt.with_percent(text, percents), numbers, allowed, measured)
                if s["checks"].get(r["check"], {}).get("moot"):
                    text = MOOT
                elif status == "confirmed" != f.status:  # 에이전트의 말과 검사가 다르면 검사를 적는다
                    text = f"검사 결과가 의심스러움으로 나왔다. {measured}"
                elif status == "open" != f.status:
                    text += " 다만 이를 뒷받침할 검사가 없어 아직 모름으로 둔다."
            rows.append(r | {"status": status, "finding": rt.fill(text, numbers) if text else ""})
        fresh = [n for n in out.new_rebuttals if n.weakness not in {r["weakness"] for r in rows}]
        base = len([r for r in rows if r["stage"] == "informed"])
        for i, n in enumerate(fresh[: max(2 - base, 0)]):
            check = pick_check(n.weakness, n.check)
            status = settle("refuted", check, s["checks"]) if check in s["checks"] else "open"
            finding = "" if left > 0 else "더 요청할 수 있는 검사 횟수를 다 써서 확인하지 못했다."
            if check in s["checks"]:
                finding = MOOT if s["checks"][check].get("moot") else check_line(s["checks"][check])
            claim = rt.salvage(n.claim, numbers, allowed, "원문은 호출 기록에 있다.")
            rows.append(dict(rebuttal_id=f"i{base + i + 1}", stage="informed", weakness=n.weakness,
                             claim=rt.fill(claim, numbers), predicted_symptom=rt.ID.sub("", n.predicted_symptom),
                             check=check, status=status, finding=finding))
        want = [*out.request_checks, *[r["check"] for r in rows if r["status"] == "open" and r["check"]]]
        want = [w for w in dict.fromkeys(want) if w in CATALOG and w not in s["checks"]]
        want = want[: self.cfg["limits"]["checks_per_request"]] if left > 0 else []
        return {"rebuttals": rows, "requested": want}

    def extra_checks(self, s: CheckView) -> dict:
        spec = StrategySpec.model_validate(s["spec"])
        return {"checks": self._checks(spec, s["requested"]), "rounds": s["rounds"] + 1, "requested": []}

    def verdict(self, s: VerdictView) -> dict:
        result = BacktestResult.model_validate(s["result"])
        unresolved = [r for r in s["rebuttals"] if r["status"] != "refuted"]
        gate = GateResult(gate="rebuttals_resolved", outcome=GateOutcome.hold if unresolved else GateOutcome.passed,
                          value=len(unresolved), threshold=0, detail=f"풀리지 않은 반박 {len(unresolved)}개")
        sealed = GateResult(gate="sealed", outcome=GateOutcome.not_run, detail="봉인 구간은 아직 열지 않았다")
        gates = [*result.gates, gate]
        if s["spec"]["tuned_on_past_results"]:
            gates.append(GateResult(gate="tuned_rule", outcome=GateOutcome.hold,
                                    detail="과거 성과를 보며 고친 규칙이라 봉인 구간도 이미 본 것으로 친다"))
        verdict = decide(gates)  # 판정은 코드가 정한다. 반박은 통과를 보류로 낮출 수만 있다
        numbers = number_table(s["result"], s["checks"])
        text, failures = self._write(s, verdict, gates, numbers)
        wrote = [s["spec"]["original_text"], *s["spec"]["interpretations"], OUR_METHOD]
        neat = lambda t: polish(honest_quotes(t, *wrote))  # noqa: E731
        rebuttals = [Rebuttal.model_validate(r | {"claim": neat(r["claim"]), "finding": neat(r["finding"])})
                     for r in s["rebuttals"]]
        parts = [text.headline, *text.reasons, text.strongest_rebuttal]
        say = lambda t: neat(rt.fill(t, numbers))  # noqa: E731
        a = self.cfg["agents"]
        report = VerdictReport(
            report_id=f"vr-{s['run_id']}", draft=True, verdict=verdict, headline=say(text.headline),
            reasons=[say(x) for x in text.reasons], strongest_rebuttal=say(text.strongest_rebuttal),
            flip_conditions=flip_conditions(verdict, [*gates, sealed], rebuttals),
            spec=StrategySpec.model_validate(s["spec"]), result_ids=[result.result_id], gates=[*gates, sealed],
            rebuttals=rebuttals, trial_count=s.get("trial_count", 1),
            cited_numbers={k: numbers[k] for k in rt.cited(*parts)},
            versions=Versions(code=code_version(), prompts={k: v["prompt"] for k, v in a.items() if k != "interpret"},
                              model=self.llm.model, data=result.data_version, gates=result.gates_version,
                              segments=load_config("segments.v1.yaml")["version"], costs=result.costs_version))
        return {"report": report.model_dump(mode="json"), "failures": failures}

    def _write(self, s: VerdictView, verdict: str, gates: list[GateResult],
               numbers: dict[str, float]) -> tuple[VerdictText, list[str]]:
        shown = "\n".join(f"- {g.gate}: {g.outcome} ({rt.gate_line(g.gate, g.value, g.threshold, g.detail)})" for g in gates)
        found_first = sorted(s["rebuttals"], key=lambda r: list(STATUS_KO).index(r["status"]))
        rebuttals = "\n".join(f"- [{STATUS_KO[r['status']]}] {WEAKNESS_KO.get(r['weakness'], r['weakness'])}: {r['claim']}"
                              f" / 확인: {r['finding'] or '없음'}" for r in found_first) or "- 없음"
        user = "\n\n".join([describe_spec(s["spec"]), "관문:\n" + shown, "반박:\n" + rebuttals,
                            "돌린 검사:\n" + _show_checks(s["checks"]), "숫자 (ID = 값):\n" + _show_numbers(numbers)])
        sources = [json.dumps(s["spec"], ensure_ascii=False), shown, _check_list(), prompt("market_rules.md"),
                   *[f"{c['summary']} {c['numbers'].get('draws', '')}" for c in s["checks"].values()]]
        allowed, percents = rt.allowed_numbers(*sources), rt.percent_only(*sources)
        tidy = lambda t: rt.with_percent(rt.plain_names(t), percents)  # noqa: E731
        ask_text, issues = user, []
        for _ in range(1 + self.cfg["limits"]["report_rewrites"]):
            try:
                out = self._ask(s["run_id"], "verdict", ask_text, VerdictText, verdict=VERDICT_KO[verdict],
                                market_rules=prompt("market_rules.md"))
            except LLMFailure as exc:
                issues.append(str(exc))
                break
            out = VerdictText(headline=tidy(out.headline), reasons=[tidy(x) for x in out.reasons],
                              strongest_rebuttal=tidy(out.strongest_rebuttal))
            found = [p for t in (out.headline, *out.reasons, out.strongest_rebuttal)
                     for p in rt.problems(t, numbers, allowed)]
            wrong = [k for k, v in SOUNDS_LIKE.items() if k != verdict and v.search(out.headline)]
            if wrong:
                found.append(f"headline이 판정({VERDICT_KO[verdict]})과 다르게 들린다")
            elif only_a_label(out.headline, s["spec"]["name"]):
                out.headline = self._plain(verdict, gates, []).headline
            if not found:
                return out, issues
            issues.append("verdict: " + " / ".join(dict.fromkeys(found)))
            if not wrong and (kept := self._drop_bad_sentences(out, numbers, allowed)):
                return kept, [*issues, "verdict: 규칙을 어긴 문장만 뺐다"]
            ask_text = f"{user}\n\n[앞서 쓴 글의 문제: {' / '.join(dict.fromkeys(found))}. 고쳐서 처음부터 다시 쓴다.]"
        return self._plain(verdict, gates, s["rebuttals"]), [*issues, "verdict: 정해진 문장으로 대신함"]

    @staticmethod
    def _drop_bad_sentences(out: VerdictText, numbers: dict[str, float], allowed: set[str]) -> VerdictText | None:
        """어긴 문장이 몇 개뿐이고 나머지로 뜻이 통하면 그 문장만 뺀다."""
        parts = [out.headline, *out.reasons, out.strongest_rebuttal]
        bad = sum(bool(rt.problems(s, numbers, allowed)) for t in parts for s in rt.SENTENCE.split(t))
        reasons = [x for t in out.reasons if (x := rt.salvage(t, numbers, allowed, ""))]
        headline, strongest = (rt.salvage(t, numbers, allowed, "") for t in (out.headline, out.strongest_rebuttal))
        if bad > MAX_DROPPED or len(reasons) < 2 or not (headline and strongest):
            return None
        return VerdictText(headline=headline, reasons=reasons, strongest_rebuttal=strongest)

    @staticmethod
    def _plain(verdict: str, gates: list[GateResult], rebuttals: list[dict]) -> VerdictText:
        """모델이 규칙을 끝내 지키지 못하면 코드가 관문 설명을 그대로 옮긴다."""
        failed = [g for g in gates if g.outcome in (GateOutcome.hold, GateOutcome.rejected)]
        names = ", ".join(rt.NAMES.get(g.gate, g.gate) for g in failed[:3]) + (" 등" if len(failed) > 3 else "")
        ending = {"pass": "모든 관문을 넘어 통과했다.",
                  "hold": f"{names} 관문 {len(failed)}개를 넘지 못해 판단 보류로 남겼다.",
                  "reject": f"{names} 관문 {len(failed)}개를 넘지 못해 기각했다."}
        worst = next((r for r in rebuttals if r["status"] != "refuted"), rebuttals[0] if rebuttals else None)
        return VerdictText(
            headline=ending[verdict],
            reasons=[rt.gate_line(g.gate, g.value, g.threshold, g.detail) for g in failed][:5] or ["관문을 모두 넘었다"],
            strongest_rebuttal=worst["claim"] if worst else "남은 반박이 없다")

    def build(self, checkpointer=None):
        g = StateGraph(State)
        g.add_node("design", self.design, input_schema=DesignView)
        g.add_node("blind_rebuttal", self.blind_rebuttal, input_schema=BlindView)
        g.add_node("backtest", self.backtest, input_schema=BacktestView)
        g.add_node("informed_rebuttal", self.informed_rebuttal, input_schema=InformedView)
        g.add_node("extra_checks", self.extra_checks, input_schema=CheckView)
        g.add_node("verdict", self.verdict, input_schema=VerdictView)
        g.add_edge(START, "design")
        g.add_edge("design", "blind_rebuttal")
        g.add_edge("blind_rebuttal", "backtest")
        g.add_edge("backtest", "informed_rebuttal")
        g.add_conditional_edges("informed_rebuttal", lambda s: "extra_checks" if s.get("requested") else "verdict",
                                ["extra_checks", "verdict"])
        g.add_edge("extra_checks", "informed_rebuttal")
        g.add_edge("verdict", END)
        return g.compile(checkpointer=checkpointer)


def start_state(run_id: str, spec: StrategySpec, trial_count: int = 1, method: str = "") -> State:
    return {"run_id": run_id, "spec": spec.model_dump(mode="json"), "method": method, "trial_count": trial_count,
            "checks": {}, "failures": []}
