"""정해 둔 답을 돌려주는 가짜 모델. 받은 입력을 모두 기억한다."""

from __future__ import annotations

import json

from arbiter.llm.client import Reply

GOOD = {
    "design": {"choices": [{"check": "subperiods", "why": "한 시기에 몰렸는지 본다"}, {"check": "peek_2026", "why": "몰래 보기"}]},
    "blind_rebuttal": {"defects": [], "concerns": [
        {"weakness": "single_regime", "claim": "오르는 장에서만 신호가 난다", "predicted_symptom": "내린 달의 초과 성과가 마이너스",
         "check": "regime_split"},
        {"weakness": "concentration", "claim": "몇 종목에 몰린다", "predicted_symptom": "상위 종목을 빼면 성과가 사라짐",
         "check": None}]},
    "informed_rebuttal": {"findings": [
        {"rebuttal_id": "b1", "status": "refuted", "finding": "내린 달의 초과 성과는 {{check.regime_split.down_excess}}였다"},
        {"rebuttal_id": "b2", "status": "open", "finding": "아직 알 수 없다"}],
        "new_rebuttals": [], "request_checks": ["delisting_zero", "peek_2026"]},
    "verdict": {"headline": "판정 이유를 관문으로 설명한다", "reasons": ["비용을 빼면 연 {{confirm.base.excess_cagr}} 차이였다"],
                "strongest_rebuttal": "한 장세에 기댄다는 반박", "flip_conditions": ["자료가 더 쌓인다"]},
}


class FakeLLM:
    model = "fake"

    def __init__(self, **override):
        self.answers = {k: [v] for k, v in GOOD.items()} | {k: v if isinstance(v, list) else [v]
                                                           for k, v in override.items()}
        self.seen: list[dict] = []
        self.turn: dict[str, int] = {}

    def complete(self, agent, system, user, *, effort, max_tokens, schema=None) -> Reply:
        self.seen.append(dict(agent=agent, system=system, user=user, effort=effort, json=schema is not None))
        if schema is None:
            return Reply("글로 쓴 답")
        k = self.turn.get(agent, 0)
        self.turn[agent] = k + 1
        answer = self.answers[agent][min(k, len(self.answers[agent]) - 1)]
        if isinstance(answer, Exception):
            raise answer
        return Reply(answer if isinstance(answer, str) else json.dumps(answer, ensure_ascii=False))

    def said_to(self, agent: str) -> str:
        return "\n".join(x["system"] + "\n" + x["user"] for x in self.seen if x["agent"] == agent)
