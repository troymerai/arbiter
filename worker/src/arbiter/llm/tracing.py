"""실행 추적. 집 PC의 Arize Phoenix가 켜져 있으면 보내고, 없으면 조용히 건너뛴다."""

from __future__ import annotations

import os
from contextlib import contextmanager
from functools import lru_cache

PHOENIX = os.environ.get("ARBITER_PHOENIX", "http://127.0.0.1:6006")


@lru_cache
def tracer():
    """흐름을 시작하기 전에 한 번 부른다. 그래야 첫 검증부터 단계가 남는다."""
    import httpx

    try:
        httpx.get(PHOENIX, timeout=1.5)
    except httpx.HTTPError:
        return None
    from openinference.instrumentation.langchain import LangChainInstrumentor
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(resource=Resource({"openinference.project.name": "arbiter"}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(f"{PHOENIX}/v1/traces")))
    LangChainInstrumentor().instrument(tracer_provider=provider)  # LangGraph의 단계가 그대로 남는다
    return provider.get_tracer("arbiter")


class _Span:
    def __init__(self, span):
        self.span = span

    def done(self, reply) -> None:
        if self.span is None:
            return
        self.span.set_attributes({
            "output.value": reply.text, "llm.token_count.prompt": reply.tokens_in,
            "llm.token_count.completion": reply.tokens_out, "arbiter.reasoning": reply.reasoning,
            "arbiter.finish_reason": reply.finish})


@contextmanager
def llm_span(name: str, meta: dict, system: str, user: str):
    t = tracer()
    if t is None:
        yield _Span(None)
        return
    from openinference.instrumentation.langchain import get_current_span
    from opentelemetry.trace import set_span_in_context

    step = get_current_span()  # 지금 도는 LangGraph 단계. 그 아래에 모델 호출을 단다
    with t.start_as_current_span(name, context=set_span_in_context(step) if step else None) as span:
        span.set_attributes({"openinference.span.kind": "LLM", "llm.model_name": meta["model"],
                             "input.value": f"[system]\n{system}\n\n[user]\n{user}",
                             **{f"arbiter.{k}": str(v) for k, v in meta.items()}})
        yield _Span(span)
