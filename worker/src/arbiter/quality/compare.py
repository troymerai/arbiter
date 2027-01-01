"""세 구조 비교를 돌리고, 점수표와 사람 채점지를 만들고, AI 채점관을 시험한다."""

from __future__ import annotations

import json
from pathlib import Path

from arbiter.quality import judge as grading
from arbiter.quality import structures
from arbiter.settings import DATA

SET, REPEATS = "test.v1.yaml", 3
FOLDER = DATA / "quality" / "structures-v1"
ANSWERS = FOLDER / "answers.jsonl"
CASES = 40


def solve(model: str | None, minutes: float | None) -> int:
    from arbiter.llm.client import Trace
    from arbiter.llm.server import running

    with running(model) as llm:
        done = structures.run_all(llm, Trace(f"structures-{llm.model}"), SET, REPEATS, ANSWERS, minutes)
    print("모두 풀었습니다" if done else "시간이 되어 멈췄습니다. 다시 돌리면 이어서 풉니다")
    return 0


def score() -> int:
    text = structures.report(structures.done_rows(ANSWERS), SET)
    (FOLDER / "score.md").write_text(text, encoding="utf-8", newline="\n")
    print(text)
    return 0


def sheet() -> int:
    """첫 바퀴의 답에서만 뽑는다. 한 번 만든 채점지는 다시 뽑지 않는다."""
    path = FOLDER / "cases.json"
    if not path.exists():
        rows = [r for r in structures.done_rows(ANSWERS) if r["repeat"] == 1]
        if len(rows) < 3 * 120:
            print(f"첫 바퀴가 아직 끝나지 않았습니다 ({len(rows)}/360)")
            return 1
        chosen = grading.pick(grading.cases(rows, SET), CASES)
        path.write_text(json.dumps(chosen, ensure_ascii=False, indent=1), encoding="utf-8")
    chosen = json.loads(path.read_text(encoding="utf-8"))
    print(grading.write_sheet(chosen, FOLDER / "채점지-40건.html"))
    return 0


def judge(human: Path | None, by: str = "사람") -> int:
    """직접 채점한 40건과 견주어, 충분히 맞으면 나머지까지 채점한다. by는 직접 채점한 쪽이다."""
    chosen = json.loads((FOLDER / "cases.json").read_text(encoding="utf-8"))
    marks = FOLDER / "judge.jsonl"
    ai = grading.graded(marks)
    if any(c["case"] not in ai for c in chosen):
        with grading.judge_server() as client:
            ai = grading.grade(client, chosen, marks)
    if human is None:
        print("AI 채점 40건을 마쳤습니다. 직접 채점한 파일을 --human으로 주면 견줍니다")
        return 0
    got = {"graded_by": by} | grading.agreement(grading.human_marks(human.read_text(encoding="utf-8"), chosen), ai)
    (FOLDER / "agreement.json").write_text(json.dumps(got, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(got, ensure_ascii=False))
    if not got["usable"]:
        print("직접 채점한 것과 충분히 맞지 않아 AI 채점을 쓰지 않습니다")
        return 1
    rest = grading.cases(structures.done_rows(ANSWERS), SET)
    with grading.judge_server() as client:
        ai = grading.grade(client, rest, marks)
    right = sum(ai[c["case"]] == "맞음" for c in rest)
    print(f"지적 {len(rest)}건 가운데 설명까지 맞은 것 {right}건")
    return 0
