import asyncio
import json
import re
from collections.abc import AsyncIterator
from time import monotonic
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

from harness.adapters.mas_mcp.mas_mcp_case_source import FakeCaseDataSource
from harness.ports import Row
from harness.settings import Settings

SCENARIOS = ("paper_applicability", "reproduction_priority", "technical_review", "paper_conflict")


def create_app(settings: Settings) -> FastAPI:
    app = FastAPI(title="Fake Agent01")
    source = FakeCaseDataSource(settings.fake_mcp_url)
    sessions: dict[str, tuple[float, list[str]]] = {}
    pending: dict[tuple[str, str], str] = {}
    expired_once: set[tuple[str, str]] = set()

    @app.post("/v1/chat/completions", response_model=None)
    async def chat(request: Request) -> JSONResponse | StreamingResponse:
        session = request.headers.get("X-Hw-Agentarts-Session-Id")
        user = request.headers.get("X-Hw-Agentgateway-User-Id")
        if not session or not user:
            return JSONResponse({"error": "missing session/user header"}, 400)
        body = await request.json()
        request_id = str(body.get("request_id") or uuid4().hex)
        key = (session, request_id)

        def packet(name: str, **data: object) -> str:
            return f"event: {name}\ndata: {json.dumps({'request_id': request_id, **data}, ensure_ascii=False)}\n\n"

        async def send() -> AsyncIterator[str]:
            last, history = sessions.get(session, (0, []))
            reply = "answers" in body
            query = pending.pop(key, "") if reply else str(body.get("query", ""))
            resumed = query.startswith("<harness_context>")
            if resumed:
                query = query.split("</harness_context>\n", 1)[-1]
            mode = settings.fake_mode
            for candidate in ("ask_user", "hide_tool_calls", "session_expired", "normal"):
                if f"#{candidate}" in query:
                    mode = candidate
                    break
            expire_key = (str(user), query)
            if last and (
                monotonic() - last > settings.fake_idle_s
                or (mode == "session_expired" and not resumed and expire_key not in expired_once)
            ):
                expired_once.add(expire_key)
                yield packet("chat.error", message="session expired")
                return
            sessions[session] = (monotonic(), history)
            if mode == "ask_user" and not reply:
                pending[key] = query
                yield packet(
                    "chat.ask_user_question",
                    questions=[
                        {
                            "id": "goal",
                            "question": "本轮优先审查哪个方面？",
                            "options": [
                                {"value": "method", "label": "方法适用性"},
                                {"value": "cost", "label": "复现成本"},
                            ],
                        }
                    ],
                )
                yield packet("chat.invocation_paused", status="waiting")
                return
            if not query:
                yield packet("chat.error", message="request_id not found")
                return
            history.append(query)
            yield packet("chat.processing_status", status="running")
            if query.strip().lower() in {"你好", "hello", "hi"}:
                answer = "你好，我可以帮你评估论文适用性、复现优先级、技术论断和论文冲突。"
                yield packet("chat.delta", content=answer)
                yield packet("chat.final", content=answer)
                return
            scenario_match = re.search(r"#?scenario=(\w+)", query)
            scenario = (
                scenario_match[1] if scenario_match and scenario_match[1] in SCENARIOS else SCENARIOS[0]
            )
            yield packet("chat.delta", content="我会先定位相关论断，再核对可用证据与适用条件。\n")
            args: Row = {"question": query, "scenario": scenario}
            if reply:
                args["task_context"] = {"user_answers": body["answers"]}
            tool_id = uuid4().hex
            if mode != "hide_tool_calls":
                yield packet(
                    "chat.tool_call", tool_name="run_eviroute_case", tool_call_id=tool_id, arguments=args
                )
            await asyncio.sleep(0.25)
            try:
                result = await source.call("run_eviroute_case", args)
            except Exception as exc:  # noqa: BLE001 — surface failures at the async boundary
                if mode != "hide_tool_calls":
                    yield packet(
                        "chat.tool_update", tool_call_id=tool_id, status="error", message=str(exc)
                    )
                yield packet("chat.error", message=f"本地 mock MCP 失败：{exc}")
                return
            if mode != "hide_tool_calls":
                yield packet(
                    "chat.tool_result",
                    tool_name="run_eviroute_case",
                    tool_call_id=tool_id,
                    result=json.dumps(result, ensure_ascii=False)[:4096],
                )
            yield packet("chat.usage_metadata", model="Fake Agent01", total_latency_ms=185)
            cid = result["case_id"]
            claims = "\n".join(f"- {x['text']}" for x in result.get("claims", [])[:4])
            questions = (
                "\n".join(f"- {q}" for q in result.get("unresolved_questions", [])[:3])
                or "- 暂无额外待核查项。"
            )
            answer = f"### 研究判断\n{result.get('summary') or result['decision']}\n\n**判定：** {result['decision']}\n\n### 主要论断\n{claims}\n\n### 待核查问题\n{questions}\n\n案例编号：{cid} · 证据：{', '.join(result.get('evidence_ids_used', [])) or '无'}"
            yield packet("chat.delta", content=f"已完成本地分析，案例编号：{cid}。")
            yield packet("chat.final", content=answer)
            sessions[session] = (monotonic(), history)

        return StreamingResponse(send(), media_type="text/event-stream")

    return app


app = create_app(Settings())
