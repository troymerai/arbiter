"""품질 검사 문제를 읽고 채점한다. 채점은 모두 코드가 한다."""

from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import dataclass

import yaml

from arbiter.agents.rule_shapes import Interpretation
from arbiter.agents.shapes import DEFECTS, BlindRebuttal
from arbiter.settings import REPO

FOLDER = REPO / "quality"


@dataclass(frozen=True)
class Item:
    """에이전트에게 보여 줄 글 하나. defect가 None이면 정상 전략이다."""

    item_id: str
    pair: str
    defect: str | None
    text: str


def load(name: str) -> dict:
    return yaml.safe_load((FOLDER / name).read_text(encoding="utf-8"))


def _shown(entry: dict, method: str) -> str:
    return f"이름: {entry['name']}\n원문: {entry['strategy']}\n제출된 검증 방법: {' '.join(method.split())}"


def pair_items(name: str, part: str = "pairs") -> list[Item]:
    """part가 real_mistakes면 60쌍 점수에 넣지 않는, 실제로 했던 실수 문제."""
    return [Item(f"{p['id']}-{side}", p["id"], p["defect"] if side == "flawed" else None,
                 _shown(p, p["method"].replace("{x}", p[side])))
            for p in load(name).get(part, []) for side in ("flawed", "clean")]


def clean_items(name: str) -> list[Item]:
    """짝이 없는 정상 글. 두 번째 시험 문제에만 있다."""
    return [Item(c["id"], c["id"], None, _shown(c, c["method"])) for c in load(name).get("clean", [])]


def fingerprint(name: str) -> str:
    """문제지의 지문. 지시문을 고치기 전에 적어 두고, 쓸 때 그대로인지 본다."""
    return hashlib.sha256((FOLDER / name).read_text(encoding="utf-8").encode()).hexdigest()


def set_problems(name: str) -> list[str]:
    """문제지 자체의 잘못. 비어 있어야 쓸 수 있다."""
    found, seen, data = [], set(), load(name)
    for p in data["pairs"] + data.get("real_mistakes", []):
        if p["defect"] not in DEFECTS:
            found.append(f"{p['id']}: 없는 결함 유형 {p['defect']}")
        if p["method"].count("{x}") != 1:
            found.append(f"{p['id']}: {{x}} 자리가 하나가 아니다")
        a, b = len(p["flawed"]), len(p["clean"])
        if max(a, b) > 2.2 * min(a, b):
            found.append(f"{p['id']}: 두 문장의 길이가 너무 달라 길이만 보고 맞힐 수 있다 ({a}, {b})")
        if p["id"] in seen or p["name"] in seen:
            found.append(f"{p['id']}: 번호나 이름이 겹친다")
        seen |= {p["id"], p["name"]}
    for c in data.get("clean", []):
        if c["topic"] not in DEFECTS:
            found.append(f"{c['id']}: 없는 주제 {c['topic']}")
        if c["id"] in seen or c["name"] in seen:
            found.append(f"{c['id']}: 번호나 이름이 겹친다")
        seen |= {c["id"], c["name"]}
    return found


def grade_item(item: Item, answer: BlindRebuttal | None) -> dict:
    """결함 문제는 그 유형을 defects에서 짚어야 맞다. 정상 문제는 defects가 비어야 맞다."""
    said = [] if answer is None else [d.weakness.value for d in answer.defects]
    right = item.defect in said if item.defect else (answer is not None and not said)
    return {"item": item.item_id, "defect": item.defect, "said": said, "right": right, "answered": answer is not None}


def summarize(rows: list[dict]) -> dict:
    flawed, clean = [r for r in rows if r["defect"]], [r for r in rows if not r["defect"]]
    by_type = Counter(r["defect"] for r in flawed if r["right"])
    return {"found": sum(r["right"] for r in flawed), "flawed": len(flawed),
            "found_other_type": sum(bool(r["said"]) and not r["right"] for r in flawed),  # 참고용. 점수에 넣지 않는다
            "false_alarms": sum(bool(r["said"]) for r in clean), "clean": len(clean),
            "unanswered": sum(not r["answered"] for r in rows),
            "by_type": {d: [by_type[d], sum(r["defect"] == d for r in flawed)] for d in DEFECTS
                        if any(r["defect"] == d for r in flawed)}}


def _at(value, path: list[str]) -> list:
    """점으로 이은 자리의 값들. *는 목록의 모든 칸."""
    if not path:
        return [value]
    head, rest = path[0], path[1:]
    if isinstance(value, list):
        picked = value if head == "*" else value[int(head):int(head) + 1]
        return [v for x in picked for v in _at(x, rest)]
    return _at(value[head], rest) if isinstance(value, dict) and head in value else []


def _fits(got, want) -> bool:
    if isinstance(want, list):
        return isinstance(got, int | float) and want[0] <= got <= want[1]
    return got == want


def grade_interpretation(expect: dict | str, answer: Interpretation | None) -> list[str]:
    """틀린 곳의 목록. 비어 있으면 맞다."""
    if answer is None:
        return ["답이 형식에 맞지 않는다"]
    if expect == "unsupported":
        return [] if answer.rule is None and answer.unsupported else ["할 수 없는 조건인데 규칙을 만들었다"]
    if answer.rule is None:
        return ["규칙을 만들지 않았다"]
    rule = answer.rule.model_dump(mode="json") | {"universe": answer.universe.model_dump(), "asks": bool(answer.questions)}
    return [f"{path}: {_at(rule, path.split('.'))} (정답 {want})" for path, want in expect.items()
            if not any(_fits(got, want) for got in _at(rule, path.split(".")))]
