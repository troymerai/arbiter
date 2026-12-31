"""모델 호출. 먼저 글로 쓰게 하고, 두 번째 호출에서 생각을 끄고 JSON으로 옮긴다.

모든 입력과 응답 원문은 지우지 않고 trace 파일에 남긴다.
"""

from __future__ import annotations

import datetime as dt
import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, ValidationError

from arbiter.llm.tracing import llm_span
from arbiter.settings import DATA, load_config


@dataclass
class Reply:
    text: str
    reasoning: str = ""
    tokens_in: int = 0
    tokens_out: int = 0
    seconds: float = 0.0
    finish: str = "stop"


class LLM(Protocol):
    model: str

    def complete(self, agent: str, system: str, user: str, *, effort: str, max_tokens: int,
                 schema: dict | None = None) -> Reply: ...


class LLMFailure(RuntimeError):
    pass


@dataclass
class Trace:
    """검증 한 건의 호출 기록. 에이전트마다 입력, 출력, 시간, 토큰, 판 번호, 실패 이유."""

    run_id: str
    folder: Path = field(default_factory=lambda: DATA / "traces")

    @property
    def path(self) -> Path:
        return self.folder / f"{self.run_id}.jsonl"

    def write(self, **row) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        row = {"at": dt.datetime.now(dt.UTC).isoformat(), "run_id": self.run_id} | row
        with self.path.open("a", encoding="utf-8") as out:
            out.write(json.dumps(row, ensure_ascii=False) + "\n")

    def rows(self) -> list[dict]:
        return [json.loads(x) for x in self.path.read_text(encoding="utf-8").splitlines()] if self.path.exists() else []


class LlamaServer:
    """llama.cpp 서버(OpenAI 호환). LangChain 연결 도구는 생각 내용을 버려서 직접 부른다."""

    def __init__(self, model: str, base_url: str, timeout: float = 900):
        from openai import OpenAI

        self.model = model
        self.pid: int | None = None
        self.client = OpenAI(base_url=base_url, api_key="local", timeout=timeout, max_retries=0)

    def complete(self, agent, system, user, *, effort, max_tokens, schema=None) -> Reply:
        cfg = load_config("agents.yaml")
        extra: dict = {"reasoning_effort": effort, "min_p": cfg["server"]["min_p"]}
        if effort == "off":
            extra["chat_template_kwargs"] = {"enable_thinking": False}
        kw: dict = {"temperature": cfg["agents"][agent]["temperature"]}
        if schema is not None:
            kw["response_format"] = {"type": "json_schema", "json_schema": {"name": agent, "schema": schema,
                                                                            "strict": True}}
            kw["temperature"] = 0.0
        begin = time.perf_counter()
        out = self.client.chat.completions.create(
            model=self.model, max_tokens=max_tokens, extra_body=extra,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}], **kw)
        choice = out.choices[0]
        usage = out.usage
        return Reply(choice.message.content or "", getattr(choice.message, "reasoning_content", "") or "",
                     usage.prompt_tokens if usage else 0, usage.completion_tokens if usage else 0,
                     time.perf_counter() - begin, choice.finish_reason or "")


def _call(llm: LLM, trace: Trace, agent: str, step: str, prompt_version: str, system: str, user: str, *,
          effort: str, max_tokens: int, schema: dict | None = None) -> Reply:
    meta = dict(agent=agent, step=step, model=llm.model, prompt_version=prompt_version, effort=effort)
    with llm_span(f"{agent}.{step}", meta, system, user) as span:
        try:
            reply = llm.complete(agent, system, user, effort=effort, max_tokens=max_tokens, schema=schema)
        except Exception as exc:
            trace.write(**meta, system=system, user=user, error=f"{type(exc).__name__}: {exc}"[:500])
            raise LLMFailure(f"{agent}: {type(exc).__name__}") from exc
        span.done(reply)
    trace.write(**meta, system=system, user=user, **asdict(reply), error=None)
    return reply


def every_field(schema):
    """기본값이 있는 칸도 꼭 적게 한다. 빼도 되는 칸이면 모델이 찾은 것을 말없이 빠뜨린다."""
    if isinstance(schema, list):
        return [every_field(v) for v in schema]
    if not isinstance(schema, dict):
        return schema
    out = {k: every_field(v) for k, v in schema.items()}
    if isinstance(out.get("properties"), dict):
        out["required"] = list(out["properties"])
    return out


def ask[T: BaseModel](llm: LLM, trace: Trace, agent: str, system: str, user: str, shape: type[T], *,
                      prompt_version: str, effort: str, max_tokens: int, attempts: int = 2) -> T:
    draft = _call(llm, trace, agent, "think", prompt_version, system, user, effort=effort, max_tokens=max_tokens)
    if not draft.text.strip():  # 생각만 하다 끝났다. 생각을 줄여 한 번 더
        draft = _call(llm, trace, agent, "think_again", prompt_version, system, user, effort="low",
                      max_tokens=max_tokens)
    if not draft.text.strip():
        raise LLMFailure(f"{agent}: 빈 답")
    schema = every_field(shape.model_json_schema())
    rule = ("아래 글의 내용을 JSON 형식으로 그대로 옮긴다. 내용을 더하거나 빼거나 고치지 않는다. "
            "글에 없는 칸은 빈 목록이나 null로 적는다. "
            "{{ID}} 모양의 표시는 글자 그대로 둔다. 형식:\n" + json.dumps(schema, ensure_ascii=False))
    ask_text, last = draft.text, ""
    for k in range(attempts):
        out = _call(llm, trace, agent, f"json_{k + 1}", prompt_version, rule, ask_text, effort="off",
                    max_tokens=max_tokens, schema=schema)
        try:
            return shape.model_validate_json(out.text)
        except ValidationError as exc:
            last = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:5])
            trace.write(agent=agent, step=f"json_{k + 1}_invalid", error=last)
            ask_text = f"{draft.text}\n\n[앞서 만든 JSON이 형식에 맞지 않았다: {last}]"
    raise LLMFailure(f"{agent}: JSON이 {attempts}번 모두 형식에 맞지 않음 ({last})")
