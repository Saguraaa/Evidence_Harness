"""Builders for the official AgentArts InvokeChat SSE events (InvokeChat.html).

Tests and fakes/fake_agent01.py share these, so there is exactly one wire format in the repo.
Every builder returns the event object that goes into `data:`; `frame()` renders the three-line SSE frame.
"""

import json
from typing import Any, Literal

Event = dict[str, Any]
Source = Literal["permission_interrupt", "confirm_interrupt", "ask_user_interrupt"]
FinalMode = Literal["patch_segment", "replace_turn", "append"]

DELTA_MAX = 2048
RESULT_MAX = 4096


def frame(name: str, data: Event, request_id: str) -> str:
    return f"id: {request_id}\nevent: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def name_of(data: Event) -> str:
    # context.usage is the one event whose event_type differs from its event name (doc quirk);
    # keepalive carries only session_id and request_id, so its name exists only on the `event:` line.
    if "event_type" not in data:
        return "keepalive"
    return "context.usage" if data["event_type"] == "chat.usage" else data["event_type"]


def frame_of(data: Event) -> str:
    return frame(name_of(data), data, data["request_id"])


def delta(session_id: str, request_id: str, content: str) -> Event:
    return {
        "event_type": "chat.delta",
        "session_id": session_id,
        "content": content[:DELTA_MAX],
        "request_id": request_id,
    }


def final(
    session_id: str, request_id: str, content: str = "", final_mode: FinalMode = "patch_segment"
) -> Event:
    return {
        "event_type": "chat.final",
        "final_mode": final_mode,
        "session_id": session_id,
        "content": content[:DELTA_MAX],
        "request_id": request_id,
    }


def final_marker(session_id: str, request_id: str) -> Event:
    return {
        "event_type": "chat.final",
        "session_id": session_id,
        "request_id": request_id,
        "is_complete": True,
    }


def closing_frames(
    session_id: str, request_id: str, content: str = "", final_mode: FinalMode = "patch_segment"
) -> list[Event]:
    return [
        final(session_id, request_id, content, final_mode),
        usage_summary(session_id, request_id, "model-x", 10, 5),
        final_marker(session_id, request_id),
    ]


def error(session_id: str, request_id: str, message: str) -> Event:
    return {
        "event_type": "chat.error",
        "error": message,
        "session_id": session_id,
        "request_id": request_id,
    }


def tool_call(
    session_id: str,
    request_id: str,
    name: str,
    tool_call_id: str,
    arguments: dict[str, Any],
    display_name: str = "",
) -> Event:
    return {
        "event_type": "chat.tool_call",
        "tool_call": {
            "name": name,
            "tool_call_id": tool_call_id,
            "arguments": json.dumps(arguments, ensure_ascii=False),
            "display_name": display_name or name,
        },
        "session_id": session_id,
        "request_id": request_id,
    }


def tool_update(
    session_id: str,
    request_id: str,
    tool_name: str,
    tool_call_id: str,
    status: Literal["in_progress", "error"],
    arguments: dict[str, Any] | None = None,
) -> Event:
    return {
        "event_type": "chat.tool_update",
        "tool_name": tool_name,
        "arguments": arguments or {},
        "tool_call_id": tool_call_id,
        "status": status,
        "session_id": session_id,
        "request_id": request_id,
    }


def persisted_bash_result(stdout: str) -> str:
    # Model the observed large-result branch, not the platform's (unknown) size threshold.
    raw = stdout.encode("utf-8")
    preview = raw[:2048].decode("utf-8", errors="ignore")
    content = (
        f"<persisted-output>\nOutput too large ({len(raw) / 1024:.1f}KB). Full output saved to: "
        f"/tmp/openjiuwen_bash_outputs/bash_fixture.txt\n\nPreview (first 2KB):\n{preview}\n...\n</persisted-output>"
    )
    return f"success=True data={ {'content': content}!r} error=None"


def tool_result(
    session_id: str, request_id: str, tool_name: str, tool_call_id: str, result: str
) -> Event:
    return {
        "event_type": "chat.tool_result",
        "result": result if tool_name == "bash" else result[:RESULT_MAX],
        "tool_name": tool_name,
        "tool_call_id": tool_call_id,
        "session_id": session_id,
        "request_id": request_id,
    }


def processing_status(
    session_id: str, request_id: str, is_processing: bool, is_complete: bool = False
) -> Event:
    return {
        "event_type": "chat.processing_status",
        "is_processing": is_processing,
        "is_complete": is_complete,
        "session_id": session_id,
        "request_id": request_id,
    }


def usage_metadata(
    session_id: str,
    request_id: str,
    model_name: str,
    total_latency_ms: int,
    input_tokens: int = 0,
    output_tokens: int = 0,
    ttft_ms: int = 0,
    tpot_ms: int = 0,
) -> Event:
    return {
        "event_type": "chat.usage_metadata",
        "metadata": {
            "usage_metadata": {
                "code": 0,
                "err_msg": "",
                "model_name": model_name,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "total_tokens": input_tokens + output_tokens,
            },
            "total_latency_ms": total_latency_ms,
            "ttft_ms": ttft_ms,
            "tpot_ms": tpot_ms,
            "result_type": "success",
        },
        "session_id": session_id,
        "request_id": request_id,
    }


def usage_summary(
    session_id: str, request_id: str, model: str, input_tokens: int = 0, output_tokens: int = 0
) -> Event:
    return {
        "event_type": "chat.usage_summary",
        "session_id": session_id,
        "usage": {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
            "cache_tokens": 0,
            "cache_hit_rate": 0.0,
        },
        "model": model,
        "usage_percent": 0.0,
        "context_window_tokens": 128000,
        "request_id": request_id,
    }


def context_usage(
    session_id: str, request_id: str, tokens_used: int = 0, context_max: int = 128000
) -> Event:
    return {
        "event_type": "chat.usage",
        "rate": tokens_used / context_max,
        "context_max": context_max,
        "tokens_used": tokens_used,
        "session_id": session_id,
        "request_id": request_id,
    }


def interrupt_result(
    session_id: str, request_id: str, intent: str = "stop", success: bool = True
) -> Event:
    return {
        "event_type": "chat.interrupt_result",
        "intent": intent,
        "success": success,
        "session_id": session_id,
        "request_id": request_id,
    }


def reasoning(session_id: str, request_id: str, content: str) -> Event:
    return {
        "event_type": "chat.reasoning",
        "session_id": session_id,
        "content": content,
        "request_id": request_id,
    }


def option(label: str, description: str = "") -> Event:
    return {"label": label, "description": description}


def question(
    text: str, header: str, options: list[Event] | None = None, multi_select: bool = False
) -> Event:
    return {"question": text, "multi_select": multi_select, "header": header, "options": options or []}


def ask_user_question(
    session_id: str, request_id: str, questions: list[Event], source: Source = "ask_user_interrupt"
) -> Event:
    return {
        "event_type": "chat.ask_user_question",
        "request_id": request_id,
        "session_id": session_id,
        "questions": questions,
        "source": source,
    }


def invocation_paused(session_id: str, request_id: str) -> Event:
    return {
        "event_type": "chat.invocation_paused",
        "awaiting_user_input": True,
        "request_id": request_id,
        "session_id": session_id,
    }


def keepalive(session_id: str, request_id: str) -> Event:
    return {"session_id": session_id, "request_id": request_id}


def all_events(session_id: str = "s1", request_id: str = "r1") -> list[Event]:
    """One sample of every official event, for parser and ingestion tests."""
    s, r = session_id, request_id
    return [
        delta(s, r, "你好"),
        final(s, r, ""),
        error(s, r, "boom"),
        tool_call(
            s,
            r,
            "bash",
            "t1",
            {"command": "python3 scripts/er_case.py run --question q", "timeout": 900},
        ),
        tool_update(s, r, "bash", "t1", "in_progress"),
        tool_result(
            s,
            r,
            "bash",
            "t1",
            persisted_bash_result(
                '{"tool":"run_eviroute_case","status":"running","case_id":"ER-0123456789","runtime_session_id":"erc-fixture","mcp_session_id":null}\n'
                + "x" * 4096
            ),
        ),
        processing_status(s, r, True),
        usage_metadata(s, r, "model-x", 120, 10, 5),
        usage_summary(s, r, "model-x", 10, 5),
        context_usage(s, r, 100),
        interrupt_result(s, r),
        ask_user_question(s, r, [question("继续？", "确认", [option("是"), option("否")])]),
        reasoning(s, r, "思考"),
        invocation_paused(s, r),
        keepalive(s, r),
    ]
