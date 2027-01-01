"""탐색 에이전트. ExploreView에 있는 것만 보고 새 규칙 하나를 낸다. 돌리고 기록하는 일은 jobs/explore.py가 한다."""

from __future__ import annotations

from arbiter.agents.graph import ExploreView, prompt
from arbiter.agents.polish import polish
from arbiter.agents.report_text import NAMES
from arbiter.agents.rule_shapes import Idea
from arbiter.llm.client import LLM, Trace, ask
from arbiter.settings import load_config

OUTCOME_KO = {"dev_fail": "탐색 구간에서 떨어짐", "confirm_fail": "확인 구간에서 떨어짐", "candidate": "후보로 뽑힘"}


def _numbers(dev: dict) -> str:
    years = ", ".join(f"{y}년 {gap:+.1%}p" for y, gap in dev["yearly"].items())
    return (f"비교 기준보다 연 {dev['excess_cagr']:+.1%}p (비용이 두 배면 {dev['excess_cagr_cost_x2']:+.1%}p), "
            f"해마다 {years}, 매매 {dev['trades']}번, 숫자를 조금 바꿔도 나은 비율 {dev['neighbors']:.0%}")


def tell(view: ExploreView) -> str:
    """에이전트에게 보낼 글."""
    lines = ["지금까지 해 본 규칙:"]
    for t in view["tries"]:
        missed = f". 못 넘은 관문: {', '.join(NAMES[g] for g in t['failed'])}" if t["failed"] else ""
        lines += [f"- {' / '.join(t['rule'])}", f"  탐색 구간(2020~2021): {_numbers(t['dev'])}",
                  f"  결과: {OUTCOME_KO[t['outcome']]}{missed}"]
    if not view["tries"]:
        lines.append("- 아직 없다")
    lines += ["", "계열마다 해 본 규칙 수: " + (", ".join(f"{k} {n}개" for k, n in view["families"].items()) or "없다"), "",
              "새 규칙을 하나 낸다."]
    return "\n".join(lines)


def propose_idea(llm: LLM, view: ExploreView, trace: Trace) -> Idea:
    cfg = load_config("agents.yaml")
    a = cfg["agents"]["explore"]
    idea = ask(llm, trace, "explore", prompt(a["prompt"]).replace("{factors}", prompt("factors.v1.md")), tell(view), Idea,
               prompt_version=a["prompt"], effort=a["effort"], max_tokens=a["max_tokens"],
               attempts=cfg["limits"]["json_attempts"])
    return idea.model_copy(update={"reason": polish(idea.reason)})
