"""LLM 호출 계량. 공급자 어댑터가 호출이 끝날 때마다(성공·실패 모두) 한 줄을 남기고, 작업자가 모아 원장에 적는다.

읽기 결과를 거쳐 사용량을 넘기면, 중간에 예외가 나거나 다시 부른 호출의 토큰이 사라진다. 그래서 호출 지점에서 센다.
collect() 밖에서는 아무것도 하지 않는다. 문제 내용·이미지·프롬프트·응답은 담지 않는다.
status: ok(응답을 받음) | unusable(응답은 받았지만 해석할 수 없거나 비었음) | LlmError.kind | error(그 밖의 예외)"""
from contextlib import contextmanager
from contextvars import ContextVar

_events: ContextVar[list | None] = ContextVar("llm_meter_events", default=None)
_call: ContextVar[str] = ContextVar("llm_meter_call", default="other")


@contextmanager
def collect():
    """이 블록 안의 호출을 모은다. 예외가 나도 그때까지 모인 목록은 남는다."""
    events = []
    token = _events.set(events)
    try:
        yield events
    finally:
        _events.reset(token)


@contextmanager
def labeled(call: str):
    """이 블록 안의 호출에 종류(segment | read | repair | redraw)를 붙인다."""
    token = _call.set(call)
    try:
        yield
    finally:
        _call.reset(token)


def add(model: str, status: str, latency_ms: int, *, input_tokens: int = 0, output_tokens: int = 0,
        thinking_tokens: int = 0, image_output_tokens: int = 0) -> None:
    events = _events.get()
    if events is not None:
        events.append({"call": _call.get(), "model": model, "status": status, "input_tokens": input_tokens,
                       "output_tokens": output_tokens, "thinking_tokens": thinking_tokens,
                       "image_output_tokens": image_output_tokens, "latency_ms": latency_ms})


def mark_unusable() -> None:
    """방금 받은 응답을 쓸 수 없을 때(형태 이상·빈 결과) 부른다. 토큰 수는 그대로 두고 상태만 바꾼다."""
    events = _events.get()
    if events and events[-1]["status"] == "ok":
        events[-1]["status"] = "unusable"
