"""1차 반박의 옛 지시문과 새 지시문을 같은 문제로 견준다.

새 지시문은 옛 문제 60쌍만 보고 다듬었다. 여기서 쓰는 두 번째 시험 문제는 그 전에 만들어 지문을 적어 두었다.
두 지시문은 같은 모델, 같은 설정으로 같은 글을 세 번씩 푼다. 어느 쪽을 먼저 묻는지는 문제마다 섞는다.
멈췄다가 다시 돌리면 남은 것만 푼다.
"""

from __future__ import annotations

import hashlib
import json
import random
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, Field, model_validator

from arbiter.agents.graph import _check_list, prompt
from arbiter.agents.shapes import DEFECTS, WEAKNESS_KO, BlindRebuttal, Concern, Defect
from arbiter.llm.client import LLM, LLMFailure, Trace, ask
from arbiter.quality import sets
from arbiter.quality.structures import done_rows
from arbiter.settings import DATA, load_config

SET, REPEATS = "test.v2.yaml", 3
SEALED = "189909a2a6e860bd8087814447f3d28ba8ffd2bac42c26436dde3ae59643f07e"  # 새 지시문을 쓰기 전에 적은 문제지의 지문
ANSWERS = DATA / "quality" / "rebuttal-v3" / "answers.jsonl"
# 재기 전에 정한 기준. 둘 다 채워야 새 지시문을 쓴다
MOST_FALSE_ALARMS = 0.10   # 새 지시문의 헛경보 비율은 이보다 높지 않고, 줄어든 폭의 95% 구간이 0을 품지 않아야 한다
WORST_FOUND = -0.05        # 결함을 찾은 비율의 차이(새 것 - 옛 것)의 95% 구간이 이보다 아래로 내려가지 않아야 한다


class PlainRebuttal(BaseModel):
    """옛 지시문과 함께 쓰던 형식."""

    defects: Annotated[list[Defect], Field(max_length=4)] = []
    concerns: Annotated[list[Concern], Field(max_length=3)] = []

    @model_validator(mode="after")
    def _only_plain_mistakes(self) -> PlainRebuttal:
        self.defects = [d for d in self.defects if d.weakness in DEFECTS]
        return self


class GroundedRebuttal(BlindRebuttal):
    """새 형식. 글에 적히지 않은 일을 근거로 든 것은 코드가 걱정거리로 옮긴다."""


@dataclass(frozen=True)
class Wording:
    name: str
    text: str
    shape: type[BaseModel]


def wordings() -> dict[str, Wording]:
    def fill(text: str) -> str:
        return text.format(checks=_check_list(), market_rules=prompt("market_rules.md"),
                           weaknesses="\n".join(f"- {k}: {v}" for k, v in WEAKNESS_KO.items()))

    return {"old": Wording("blind_rebuttal.v2.md", fill(prompt("blind_rebuttal.v2.md")), PlainRebuttal),
            "new": Wording("blind_rebuttal.v3.md", fill(prompt("blind_rebuttal.v3.md")), GroundedRebuttal)}


@dataclass(frozen=True)
class Task:
    repeat: int
    wording: str
    item: sets.Item

    @property
    def key(self) -> str:
        return f"{self.repeat}|{self.wording}|{self.item.item_id}"


def items(name: str = SET) -> list[sets.Item]:
    return [*sets.pair_items(name), *sets.clean_items(name)]


def tasks(todo: list[sets.Item], repeats: int = REPEATS, which: tuple[str, ...] = ("old", "new"),
          seed: int = 20270102) -> Iterator[Task]:
    """한 바퀴 안에서 문제의 순서를 섞고, 한 문제 안에서 두 지시문의 순서를 섞는다."""
    for k in range(1, repeats + 1):
        rng = random.Random(seed + k)
        for item in rng.sample(todo, len(todo)):
            for wording in rng.sample(which, len(which)):
                yield Task(k, wording, item)


def mark(todo: list[sets.Item], both: dict[str, Wording]) -> str:
    """지시문, 형식, 설정, 문제의 지문. 하나라도 바뀌면 앞서 푼 것과 섞지 않는다."""
    parts = [w.text + json.dumps(w.shape.model_json_schema(), sort_keys=True) for w in both.values()]
    agent = {k: v for k, v in load_config("agents.yaml")["agents"]["blind_rebuttal"].items() if k != "prompt"}
    return hashlib.sha256("\n".join([*parts, json.dumps(agent, sort_keys=True), *(i.text for i in todo)]).encode()
                          ).hexdigest()[:8]


def run_all(llm: LLM, trace: Trace, todo: list[sets.Item], path: Path = ANSWERS, repeats: int = REPEATS,
            which: tuple[str, ...] = ("old", "new"), minutes: float | None = None,
            log: Callable[[str], None] = print) -> bool:
    """남은 문제를 푼다. 정한 시간이 지나면 멈춘다. 다 풀었으면 True."""
    both, cfg, begin = wordings(), load_config("agents.yaml"), time.monotonic()
    agent, now = cfg["agents"]["blind_rebuttal"], mark(todo, both)
    if other := {r["mark"] for r in done_rows(path)} - {now}:
        raise SystemExit(f"앞서 푼 것({', '.join(sorted(other))})과 지시문이나 문제가 다르다({now}). 새 파일로 시작한다")
    have = {r["key"] for r in done_rows(path)}
    path.parent.mkdir(parents=True, exist_ok=True)
    left = [t for t in tasks(todo, repeats, which) if t.key not in have]
    for n, t in enumerate(left):
        if minutes is not None and time.monotonic() - begin > minutes * 60:
            return False
        w, start = both[t.wording], time.monotonic()
        try:
            answer = ask(llm, trace, "blind_rebuttal", w.text, t.item.text, w.shape, prompt_version=w.name,
                         effort=agent["effort"], max_tokens=agent["max_tokens"], attempts=cfg["limits"]["json_attempts"])
        except LLMFailure:
            answer = None
        row = {"key": t.key, "repeat": t.repeat, "wording": t.wording, "item": t.item.item_id, "pair": t.item.pair,
               "defect": t.item.defect, "model": llm.model, "mark": now, "seconds": round(time.monotonic() - start, 1)}
        graded = sets.grade_item(t.item, answer)
        row |= {k: graded[k] for k in ("said", "right", "answered")}
        row |= {"evidence": [] if answer is None else [d.evidence for d in answer.defects],
                "concerns": [] if answer is None else [[c.weakness.value, c.claim] for c in answer.concerns]}
        with path.open("a", encoding="utf-8") as out:
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
        log(f"{len(have) + n + 1}/{len(have) + len(left)} {t.key} {'맞음' if row['right'] else '틀림'} {row['said']}")
    return True


# ---- 셈


def _gap(rows: list[dict], value: Callable[[dict], bool], draws: int = 10_000, seed: int = 7) -> dict:
    """비율의 차이(새 것 - 옛 것)와 95% 구간. 문제를 통째로 다시 뽑아서, 같은 문제를 세 번 푼 것을 따로 세지 않는다."""
    import numpy as np

    by: dict[str, dict[str, list[bool]]] = {}
    for r in rows:
        by.setdefault(r["pair"], {"old": [], "new": []})[r["wording"]].append(value(r))
    gap = np.array([np.mean(v["new"]) - np.mean(v["old"]) for _, v in sorted(by.items()) if v["new"] and v["old"]])
    if not len(gap):
        return {"gap": 0.0, "low": 0.0, "high": 0.0, "items": 0}
    picks = np.random.default_rng(seed).integers(0, len(gap), size=(draws, len(gap)))
    low, high = np.percentile(gap[picks].mean(axis=1), [2.5, 97.5])
    return {"gap": float(gap.mean()), "low": float(low), "high": float(high), "items": len(gap)}


def summary(rows: list[dict]) -> dict:
    """헛경보는 답을 못 한 것을 빼지 않고, 결함 찾기에서 답을 못 한 것은 못 찾은 것으로 센다."""
    flawed, clean = [r for r in rows if r["defect"]], [r for r in rows if not r["defect"]]

    def rate(part: list[dict], wording: str, value: Callable[[dict], bool]) -> dict:
        got = [r for r in part if r["wording"] == wording]
        return {"count": sum(value(r) for r in got), "of": len(got),
                "by_repeat": [sum(value(r) for r in got if r["repeat"] == k) for k in sorted({r["repeat"] for r in got})]}

    def alarm(r: dict) -> bool:
        return bool(r["said"])

    def found(r: dict) -> bool:
        return r["right"]

    out = {w: {"false_alarms": rate(clean, w, alarm), "found": rate(flawed, w, found),
               "unanswered": sum(not r["answered"] for r in rows if r["wording"] == w),
               "seconds": sorted(r["seconds"] for r in rows if r["wording"] == w)} for w in ("old", "new")}
    for w in out.values():
        w["seconds"] = w["seconds"][len(w["seconds"]) // 2] if w["seconds"] else None
    alarms, finds = _gap(clean, alarm), _gap(flawed, found)
    new = out["new"]["false_alarms"]
    fewer = bool(new["of"]) and new["count"] / new["of"] <= MOST_FALSE_ALARMS and alarms["high"] < 0
    kept = bool(flawed) and finds["low"] >= WORST_FOUND
    return out | {"false_alarm_gap": alarms, "found_gap": finds, "fewer_false_alarms": fewer, "finds_as_well": kept,
                  "use_new": fewer and kept}


def report(rows: list[dict], name: str = SET) -> str:
    got = summary(rows)
    label = {"old": "옛 지시문", "new": "새 지시문"}
    lines = ["# 1차 반박 지시문 비교", "", f"문제: {name}, 답 {len(rows)}개. 괄호 안은 바퀴마다의 값이다.", "",
             "| 지시문 | 정상인 글을 의심함 | 결함을 찾음 | 답을 못 함 | 답 하나에 걸린 시간 |", "|---|---|---|---:|---:|"]
    for w in ("old", "new"):
        a, f = got[w]["false_alarms"], got[w]["found"]
        lines.append(f"| {label[w]} | {a['count']}/{a['of']} ({', '.join(map(str, a['by_repeat']))}) "
                     f"| {f['count']}/{f['of']} ({', '.join(map(str, f['by_repeat']))}) | {got[w]['unanswered']} "
                     f"| {got[w]['seconds']}초 |")
    a, f = got["false_alarm_gap"], got["found_gap"]
    lines += ["", "| 새 것에서 옛 것을 뺀 값 | 차이 | 95% 구간 |", "|---|---:|---|",
              f"| 정상인 글을 의심한 비율 | {a['gap']:+.1%}p | {a['low']:+.1%}p ~ {a['high']:+.1%}p |",
              f"| 결함을 찾은 비율 | {f['gap']:+.1%}p | {f['low']:+.1%}p ~ {f['high']:+.1%}p |", "",
              f"- 헛경보 기준(새 지시문이 {MOST_FALSE_ALARMS:.0%} 이하이고, 줄어든 폭의 구간이 0을 품지 않음): "
              f"{'채웠다' if got['fewer_false_alarms'] else '못 채웠다'}",
              f"- 결함 찾기 기준(구간이 {WORST_FOUND:.0%}p 아래로 내려가지 않음): "
              f"{'채웠다' if got['finds_as_well'] else '못 채웠다'}",
              f"- 결론: {'새 지시문을 쓴다' if got['use_new'] else '옛 지시문을 그대로 쓴다'}"]
    return "\n".join(lines) + "\n"


def solve(model: str | None, minutes: float | None) -> int:
    """문제지가 그대로인지 먼저 본다. 바뀌었으면 풀지 않는다."""
    from arbiter.llm.server import running

    if sets.fingerprint(SET) != SEALED:
        raise SystemExit("두 번째 시험 문제가 지문을 적은 뒤에 바뀌었다")
    with running(model) as llm:
        done = run_all(llm, Trace(f"reprompt-{llm.model}"), items(), minutes=minutes)
    print(report(done_rows(ANSWERS)) if done else "시간이 되어 멈췄습니다. 다시 돌리면 이어서 풉니다")
    return 0
