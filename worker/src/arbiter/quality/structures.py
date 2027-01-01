"""세 구조 비교: 에이전트 하나, 일반 반박, 결과를 가린 반박.

세 구조는 같은 모델, 같은 설정, 같은 호출 수(두 번)를 쓴다. 다른 것은 아래 두 가지뿐이다.
- 첫 번째 검토가 백테스트 결과를 보는가 (결과를 가린 반박만 못 본다)
- 두 번째에 스스로 다시 보는가, 다른 역할이 판결하는가

한 문제를 풀 때마다 파일에 적는다. 멈췄다가 다시 돌리면 남은 문제만 푼다.
"""

from __future__ import annotations

import hashlib
import json
import random
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, Field

from arbiter.agents.graph import _check_list, prompt
from arbiter.agents.shapes import DEFECTS, WEAKNESS_KO, BlindRebuttal, Defect, Text
from arbiter.llm.client import LLM, LLMFailure, Trace, ask
from arbiter.quality import sets
from arbiter.settings import load_config

STRUCTURES = {"single": "에이전트 하나", "open": "일반 반박", "blind": "결과를 가린 반박"}
VERSION = "structures.v1"
FIRST_ROLE = {  # 1차 반박 지시문의 첫 문단만 바꾼다. 나머지 지시는 세 구조가 같다
    "single": ("너는 투자 전략을 혼자 검증하는 사람이다. 전략과 검증 방법, 백테스트 결과가 함께 주어진다. 모두 보고, "
               "이 결과를 믿어도 되는지 따진다."),
    "open": "너는 투자 전략의 허점을 찾는 사람이다. 전략과 검증 방법, 백테스트 결과가 함께 주어진다. 모두 보고 따진다.",
}
JUDGE = ("너는 투자 전략 검증의 판결을 맡은 사람이다. 전략과 검증 방법, 백테스트 결과, 그리고 반박을 맡은 사람이 낸 "
         "지적이 주어진다. 이 결과를 믿어도 되는지 정한다.")
FINAL_ROLE = {"single": "너는 투자 전략을 혼자 검증하는 사람이다. 전략과 검증 방법, 백테스트 결과, 그리고 네가 앞서 쓴 "
                        "지적이 주어진다. 스스로 다시 보고, 이 결과를 믿어도 되는지 정한다.", "open": JUDGE, "blind": JUDGE}


class Final(BaseModel):
    defects: Annotated[list[Defect], Field(max_length=4)] = []
    reason: Text


@dataclass(frozen=True)
class Task:
    repeat: int
    structure: str
    item: sets.Item

    @property
    def key(self) -> str:
        return f"{self.repeat}|{self.structure}|{self.item.item_id}"


def result_tables(name: str = "results.v1.yaml") -> dict[str, str]:
    """문제마다 붙이는 결과 표. 한 쌍의 양쪽에 똑같은 표가 붙어서, 표만 보고는 결함을 알 수 없다."""
    out = {}
    for pair, r in sets.load(name)["tables"].items():
        out[pair] = "\n".join([
            "백테스트 결과 (낸 사람이 적은 값):",
            f"- 연수익률 {r['cagr']}%, 비교 기준 {r['benchmark']}%",
            f"- 변동성 {r['volatility']}%, 샤프 비율 {r['sharpe']}, 최대 낙폭 -{r['drawdown']}%",
            f"- 돈을 번 달의 비율 {r['win_months']}%"])
    return out


def first_prompt(structure: str) -> str:
    text = prompt(load_config("agents.yaml")["agents"]["blind_rebuttal"]["prompt"])
    if structure != "blind":
        text = FIRST_ROLE[structure] + "\n\n" + text.split("\n\n", 1)[1]
    return text.format(checks=_check_list(), market_rules=prompt("market_rules.md"),
                       weaknesses="\n".join(f"- {k}: {v}" for k, v in WEAKNESS_KO.items()))


def final_prompt(structure: str) -> str:
    text = (Path(__file__).parent / "prompts/final.v1.md").read_text(encoding="utf-8")
    return text.format(role=FINAL_ROLE[structure], market_rules=prompt("market_rules.md"),
                       weaknesses="\n".join(f"- {k}: {WEAKNESS_KO[k]}" for k in DEFECTS))


def mark(set_name: str) -> str:
    """지시문, 설정, 문제, 결과 표의 지문. 도중에 하나라도 바뀌면 앞서 푼 것과 섞지 않는다."""
    agents = load_config("agents.yaml")["agents"]
    parts = [first_prompt(s) + final_prompt(s) for s in STRUCTURES] + [i.text for i in sets.pair_items(set_name)]
    parts += [json.dumps(x, ensure_ascii=False, sort_keys=True)
              for x in (result_tables(), agents["blind_rebuttal"], agents["informed_rebuttal"])]
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()[:8]


def _shown(first: BlindRebuttal) -> str:
    lines = [f"- [결함] {WEAKNESS_KO[d.weakness]}: {d.evidence}" for d in first.defects]
    lines += [f"- [걱정거리] {WEAKNESS_KO[c.weakness]}: {c.claim}" for c in first.concerns]
    return "\n".join(lines) or "- 지적할 것이 없다고 했다."


def solve(llm: LLM, trace: Trace, structure: str, item: sets.Item, table: str) -> dict:
    """두 번 묻는다. 첫 번째는 지적, 두 번째는 확정. 답을 못 하면 None으로 남긴다."""
    cfg = load_config("agents.yaml")

    def call(agent: str, system: str, user: str, shape):
        a = cfg["agents"][agent]
        try:
            return ask(llm, trace, agent, system, user, shape, prompt_version=f"{VERSION}/{structure}", effort=a["effort"],
                       max_tokens=a["max_tokens"], attempts=cfg["limits"]["json_attempts"])
        except LLMFailure:
            return None

    seen = item.text if structure == "blind" else f"{item.text}\n\n{table}"
    first = call("blind_rebuttal", first_prompt(structure), seen, BlindRebuttal)
    final = call("informed_rebuttal", final_prompt(structure), "\n\n".join(
        [item.text, table, "앞서 나온 지적:\n" + _shown(first or BlindRebuttal())]), Final)

    def told(answer) -> dict:
        row = sets.grade_item(item, answer)
        return {"said": row["said"], "right": row["right"], "answered": row["answered"],
                "evidence": [] if answer is None else [d.evidence for d in answer.defects]}

    return {"first": told(first), "final": told(final)}


def tasks(set_name: str, repeats: int, seed: int = 20270101) -> Iterator[Task]:
    """한 바퀴 안에서 문제와 구조의 순서를 섞는다. 중간에 멈춰도 한 구조만 많이 풀린 채 남지 않는다."""
    items = sets.pair_items(set_name)
    for k in range(1, repeats + 1):
        order = [Task(k, s, i) for i in items for s in STRUCTURES]
        blocks = [order[j: j + len(STRUCTURES)] for j in range(0, len(order), len(STRUCTURES))]
        rng = random.Random(seed + k)
        rng.shuffle(blocks)
        for block in blocks:
            rng.shuffle(block)
            yield from block


def done_rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()] if path.exists() else []


def run_all(llm: LLM, trace: Trace, set_name: str, repeats: int, path: Path, minutes: float | None = None,
            log: Callable[[str], None] = print) -> bool:
    """남은 문제를 푼다. 정한 시간이 지나면 멈춘다. 다 풀었으면 True."""
    import time

    tables, now, begin = result_tables(), mark(set_name), time.monotonic()
    if other := {r["mark"] for r in done_rows(path)} - {now}:
        raise SystemExit(f"앞서 푼 것({', '.join(sorted(other))})과 지시문이나 문제가 다르다({now}). 새 파일로 시작한다")
    have = {r["key"] for r in done_rows(path)}
    path.parent.mkdir(parents=True, exist_ok=True)
    left = [t for t in tasks(set_name, repeats) if t.key not in have]
    for n, t in enumerate(left):
        if minutes is not None and time.monotonic() - begin > minutes * 60:
            return False
        row = {"key": t.key, "repeat": t.repeat, "structure": t.structure, "item": t.item.item_id, "pair": t.item.pair,
               "defect": t.item.defect, "model": llm.model, "mark": now}
        row |= solve(llm, trace, t.structure, t.item, tables[t.item.pair])
        with path.open("a", encoding="utf-8") as out:
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
        log(f"{len(have) + n + 1}/{len(have) + len(left)} {t.key} {'맞음' if row['final']['right'] else '틀림'}")
    return True


# ---- 셈


def score(rows: list[dict], step: str) -> dict:
    flawed, clean = [r for r in rows if r["defect"]], [r for r in rows if not r["defect"]]
    return {"found": sum(r[step]["right"] for r in flawed), "flawed": len(flawed),
            "false_alarms": sum(bool(r[step]["said"]) for r in clean), "clean": len(clean),
            "right": sum(r[step]["right"] for r in rows), "asked": len(rows),
            "unanswered": sum(not r[step]["answered"] for r in rows)}


def difference(rows: list[dict], a: str, b: str, step: str = "final", draws: int = 10_000, seed: int = 7) -> dict:
    """맞힌 비율의 차이(a - b)와 95% 구간. 문제 쌍을 통째로 다시 뽑아서, 같은 문제를 여러 번 푼 것을 따로 세지 않는다."""
    import numpy as np

    pairs = sorted({r["pair"] for r in rows})
    rate = {s: {p: [] for p in pairs} for s in (a, b)}
    for r in rows:
        if r["structure"] in rate:
            rate[r["structure"]][r["pair"]].append(r[step]["right"])
    pairs = [p for p in pairs if rate[a][p] and rate[b][p]]
    gap = np.array([np.mean(rate[a][p]) - np.mean(rate[b][p]) for p in pairs])
    picks = np.random.default_rng(seed).integers(0, len(gap), size=(draws, len(gap)))
    low, high = np.percentile(gap[picks].mean(axis=1), [2.5, 97.5])
    return {"a": a, "b": b, "gap": float(gap.mean()), "low": float(low), "high": float(high), "pairs": len(pairs)}


def summary(rows: list[dict]) -> dict:
    by = {s: [r for r in rows if r["structure"] == s] for s in STRUCTURES}
    repeats = sorted({r["repeat"] for r in rows})
    return {
        "structures": {s: {"final": score(v, "final"), "first": score(v, "first"),
                           "by_repeat": [score([r for r in v if r["repeat"] == k], "final") for k in repeats]}
                       for s, v in by.items()},
        # 1차 반박만의 점수. 통과 기준(결함 48/60 이상, 헛경보 12/60 이하)은 이 점수로 본다
        "blind_first_by_repeat": [score([r for r in by["blind"] if r["repeat"] == k], "first") for k in repeats],
        "differences": [difference(rows, a, b) for a, b in (("blind", "open"), ("blind", "single"), ("open", "single"))
                        if by[a] and by[b]]}


NEEDS = {"found": 48, "false_alarms": 12, "each": 60}  # 시험 문제의 통과 기준. 문제를 만들 때 정했다


def report(rows: list[dict], set_name: str) -> str:
    """세 구조의 점수를 표로 적는다. 통과 기준은 첫 바퀴의 1차 반박 점수로만 본다."""
    got = summary(rows)
    lines = ["# 세 구조 비교", "", f"문제: {set_name}, 답 {len(rows)}개.",
             "찾은 결함과 헛경보는 첫 바퀴의 값이고, 괄호 안은 바퀴마다의 값이다.", "",
             "| 구조 | 찾은 결함 | 헛경보 | 모두 합쳐 맞힌 비율 | 답을 못 함 |", "|---|---|---|---|---|"]
    for s, v in got["structures"].items():
        each, final = v["by_repeat"], v["final"]
        if not final["asked"]:
            continue

        def cell(key: str, whole: str, each=each) -> str:
            return f"{each[0][key]}/{each[0][whole]} ({', '.join(str(e[key]) for e in each)})"

        lines.append(f"| {STRUCTURES[s]} | {cell('found', 'flawed')} | {cell('false_alarms', 'clean')} "
                     f"| {final['right'] / final['asked']:.1%} | {final['unanswered']} |")
    lines += ["", "| 견준 두 구조 | 맞힌 비율의 차이 | 95% 구간 | 말할 수 있는 것 |", "|---|---|---|---|"]
    for d in got["differences"]:
        said = "차이가 있다" if d["low"] > 0 or d["high"] < 0 else "차이가 있다고 말할 수 없다"
        lines.append(f"| {STRUCTURES[d['a']]} - {STRUCTURES[d['b']]} | {d['gap']:+.1%}p "
                     f"| {d['low']:+.1%}p ~ {d['high']:+.1%}p | {said} |")
    first = got["blind_first_by_repeat"][0] if got["blind_first_by_repeat"] else None
    if first and first["flawed"] == first["clean"] == NEEDS["each"]:
        ok = first["found"] >= NEEDS["found"] and first["false_alarms"] <= NEEDS["false_alarms"]
        lines += ["", f"통과 기준은 결함 {NEEDS['found']}개 이상, 헛경보 {NEEDS['false_alarms']}개 이하다.",
                  f"1차 반박은 결함 {first['found']}개를 찾고 헛경보 {first['false_alarms']}개를 냈다. "
                  f"기준을 {'넘었다' if ok else '못 넘었다'}."]
    else:
        lines += ["", "첫 바퀴가 아직 끝나지 않아 통과 기준은 말할 수 없다."]
    return "\n".join(lines) + "\n"
