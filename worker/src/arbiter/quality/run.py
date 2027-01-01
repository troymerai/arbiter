"""모델로 품질 문제를 풀고 결과를 파일로 남긴다."""

from __future__ import annotations

import datetime as dt
import json
import threading
import time
from collections.abc import Callable
from pathlib import Path

from arbiter.agents.graph import _check_list, prompt
from arbiter.agents.shapes import WEAKNESS_KO, BlindRebuttal
from arbiter.jobs.interpret import interpret
from arbiter.llm.client import LLM, LLMFailure, Trace, ask
from arbiter.quality import sets
from arbiter.settings import DATA, load_config

RESULTS = DATA / "quality"
INTERPRET = "interpret.v2.yaml"


class RamWatch:
    """도는 동안 남은 RAM의 가장 작은 값을 잰다."""

    def __init__(self, read: Callable[[], int], every: float = 1.0):
        self.read, self.every, self.low, self._stop = read, every, read(), threading.Event()

    def __enter__(self) -> RamWatch:
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return self

    def _loop(self) -> None:
        while not self._stop.wait(self.every):
            self.low = min(self.low, self.read())

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        self._thread.join(5)


def _ask(llm: LLM, trace: Trace, agent: str, user: str, shape, **fmt):
    a = load_config("agents.yaml")["agents"][agent]
    try:
        return ask(llm, trace, agent, prompt(a["prompt"]).format(**fmt), user, shape, prompt_version=a["prompt"],
                   effort=a["effort"], max_tokens=a["max_tokens"],
                   attempts=load_config("agents.yaml")["limits"]["json_attempts"])
    except LLMFailure:
        return None


def solve_pairs(llm: LLM, trace: Trace, items: list[sets.Item], log: Callable[[str], None] = print) -> dict:
    rows = []
    for item in items:
        answer = _ask(llm, trace, "blind_rebuttal", item.text, BlindRebuttal, checks=_check_list(),
                      market_rules=prompt("market_rules.md"),
                      weaknesses="\n".join(f"- {k}: {v}" for k, v in WEAKNESS_KO.items()))
        row = sets.grade_item(item, answer) | {
            "evidence": [] if answer is None else [d.evidence for d in answer.defects]}
        rows.append(row)
        mark = "맞음" if row["right"] else "틀림"
        log(f"  {item.item_id}: {mark} 정답 {item.defect or '정상'}, 답 {row['said'] or '정상'}")
    return {"summary": sets.summarize(rows), "rows": rows}


def solve_interpret(llm: LLM, trace: Trace, log: Callable[[str], None] = print) -> dict:
    rows = []
    for item in sets.load(INTERPRET)["items"]:
        try:
            answer = interpret(llm, item["text"], [], trace)  # 웹에서 쓰는 것과 같은 길이다
        except LLMFailure:
            answer = None
        wrong = sets.grade_interpretation(item["expect"], answer)
        rows.append({"item": item["id"], "right": not wrong, "wrong": wrong,
                     "answer": None if answer is None else answer.model_dump(mode="json")})
        log(f"  {item['id']}: {'맞음' if not wrong else '틀림 ' + '; '.join(wrong)}")
    return {"summary": {"right": sum(r["right"] for r in rows), "asked": len(rows)}, "rows": rows}


def call_stats(rows: list[dict]) -> dict:
    """호출 기록에서 속도와 형식 실패를 센다."""
    calls = [r for r in rows if r.get("tokens_out")]
    long = [r for r in calls if r["tokens_out"] >= 200]
    return {"calls": len(calls), "tokens_out": sum(r["tokens_out"] for r in calls),
            "tokens_per_second": round(sum(r["tokens_out"] for r in long) / max(sum(r["seconds"] for r in long), 1e-9), 1),
            "json_first_try_failed": sum(r["step"] == "json_1_invalid" for r in rows),
            "json_failed_twice": sum(r["step"] == "json_2_invalid" for r in rows),
            "cut_off": sum(r.get("finish") == "length" for r in calls),
            "errors": sum(bool(r.get("error")) and not r["step"].endswith("_invalid") for r in rows)}


def store(kind: str, model: str, data: dict, folder: Path = RESULTS) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{kind}-{model}-{dt.datetime.now():%Y%m%d-%H%M%S}.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def note_measured(out: dict, path: Path = sets.FOLDER / "measured.yaml") -> None:
    """마지막으로 잰 판을 저장소에 남긴다. 다시 재지 않고 에이전트를 바꾸면 자동 시험이 걸린다."""
    from arbiter.jobs.verify import prompts_mark

    s = out["pairs"]["summary"]
    path.write_text(
        "# 연습 12쌍을 마지막으로 잰 결과. arbiter-quality practice가 고쳐 쓴다. 손으로 고치지 않는다.\n"
        f"measured_on: {dt.date.today()}\nagents: '{prompts_mark()}'\nmodel: {out['model']}\n"  # 숫자뿐인 지문도 글자다
        f"found: {s['found']}/{s['flawed']}\nfalse_alarms: {s['false_alarms']}/{s['clean']}\n",
        encoding="utf-8", newline="\n")


def run_interpret(model: str | None) -> Path:
    """말로 적은 전략 40개를 규칙으로 옮겨 본다."""
    from arbiter.llm.server import running

    begin = time.monotonic()
    with running(model) as llm:
        trace = Trace(f"quality-interpret-{llm.model}-{dt.datetime.now():%Y%m%d-%H%M%S}")
        out = {"kind": "interpret", "model": llm.model, "set": INTERPRET, "interpret": solve_interpret(llm, trace)}
    out |= {"calls": call_stats(trace.rows()), "minutes": round((time.monotonic() - begin) / 60, 1)}
    print(json.dumps({"interpret": out["interpret"]["summary"], "calls": out["calls"], "minutes": out["minutes"]},
                     ensure_ascii=False))
    return store("interpret", out["model"], out)


def run(kind: str, model: str | None, pairs: int | None = None) -> Path:
    """kind: compare(해석 40개와 연습 문제 앞 6쌍), practice(연습 전체), test(시험 전체)."""
    if kind == "interpret":
        return run_interpret(model)
    from arbiter.llm.memory import available_mib
    from arbiter.llm.server import running

    name = "test.v1.yaml" if kind == "test" else "practice.v1.yaml"
    if bad := sets.set_problems(name):
        raise SystemExit("문제지를 먼저 고쳐야 한다: " + "; ".join(bad))
    items = sets.pair_items(name)
    count = pairs or (6 if kind == "compare" else None)
    items = items[: 2 * count] if count else items
    begin = time.monotonic()
    with running(model) as llm, RamWatch(available_mib) as ram:
        trace = Trace(f"quality-{kind}-{llm.model}-{dt.datetime.now():%Y%m%d-%H%M%S}")
        out: dict = {"kind": kind, "model": llm.model, "set": name}
        if kind == "compare":
            out["interpret"] = solve_interpret(llm, trace)
        out["pairs"] = solve_pairs(llm, trace, items)
        if kind == "test":  # 점수에 넣지 않고 따로 적는다
            out["real_mistakes"] = solve_pairs(llm, trace, sets.pair_items(name, "real_mistakes"))
    out |= {"calls": call_stats(trace.rows()), "ram_low_mib": ram.low, "minutes": round((time.monotonic() - begin) / 60, 1)}
    path = store(kind, llm.model, out)
    if kind == "practice" and pairs is None:
        note_measured(out)
    print(json.dumps({"pairs": out["pairs"]["summary"], "interpret": out.get("interpret", {}).get("summary"),
                      "calls": out["calls"], "ram_low_mib": ram.low, "minutes": out["minutes"]}, ensure_ascii=False))
    return path
