import asyncio
import re
from contextlib import aclosing
from time import monotonic
from typing import Any

import httpx

from agentarts_client.invoke_chat import InvokeChatClient
from agentarts_client.signing import V11Signer
from agentarts_client.turn_assembler import TurnAssembler, TurnAssemblyError
from contracts import EventType
from contracts.errors import DomainError
from er_mcp.domain.models import Action, AgentResult
from er_mcp.ports import CredentialProvider

from .prompts import ACTION_AGENT, EXPECTED_FIELDS, build_prompt, find_json_object


class AgentReplyError(ValueError):
    pass


class ManagedIamAgent:
    def __init__(
        self,
        urls: dict[str, str],
        credentials: CredentialProvider,
        region: str,
        user_id: str,
        timeout_s: float,
        *,
        deadline: float | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.urls, self.credentials, self.region = urls, credentials, region
        self.user_id, self.timeout_s, self.deadline, self.transport = (
            user_id,
            timeout_s,
            deadline,
            transport,
        )

    def invoke(self, action: Action, context: dict[str, Any]) -> AgentResult:
        return asyncio.run(self.invoke_async(action, context))

    async def invoke_async(self, action: Action, context: dict[str, Any]) -> AgentResult:
        started = monotonic()
        agent_id = ACTION_AGENT[action]
        case_id = str(context["task"]["case_id"]).removeprefix("ER-")
        step = context.get("step")
        meta: dict[str, Any] = {
            "session_id": None,
            "request_id": None,
            "final_mode": None,
            "tools": [],
            "http_status": None,
        }
        result = AgentResult(agent_id=agent_id, action=action.value, success=False, observability=meta)
        ak, sk, token = self.credentials.credentials()
        try:
            if (
                not isinstance(step, int)
                or isinstance(step, bool)
                or step < 1
                or step.bit_length() > 190
            ):
                raise AgentReplyError("案例步骤号不合法")
            session_id = f"ER-{case_id}-{agent_id[-2:]}-{step}"
            if len(session_id) > 64 or not re.fullmatch(
                r"ER-[A-Za-z0-9_-]+-[0-9]{2}-[0-9]+", session_id
            ):
                raise AgentReplyError("案例会话 ID 不合法")
            meta["session_id"] = session_id
            url = self.urls.get(agent_id)
            if not url:
                raise AgentReplyError(f"未配置 {agent_id} 的 InvokeChat 地址")
            timeout = (
                min(self.timeout_s, self.deadline - monotonic())
                if self.deadline is not None
                else self.timeout_s
            )
            if timeout <= 0:
                raise TimeoutError
            client = InvokeChatClient(
                url,
                V11Signer(ak, sk, self.region, token),
                timeout_s=timeout,
                transport=self.transport,
                include_error_body=False,
                on_status=lambda status: meta.update(http_status=status),
            )
            prompt = build_prompt(action, context)
            async with asyncio.timeout(timeout):
                answer = await self._answer(client, session_id, prompt, meta)
            data = find_json_object(answer)
            if data is None:
                raise AgentReplyError("回答不是完整的 JSON 对象")
            for key, kind in EXPECTED_FIELDS[action].items():
                if not isinstance(data.get(key), kind):
                    raise AgentReplyError(f"缺少或类型不符的字段：{key}")
            result.success = True
            result.data = data
            result.raw_text = answer
            result.estimated_tokens = max(1, len(prompt) // 4 + len(answer) // 4)
        except (TimeoutError, httpx.TimeoutException):
            result.error = "子 Agent 请求超时"
        except httpx.HTTPError as exc:
            result.error = f"子 Agent 网络错误：{type(exc).__name__}"
        except (DomainError, AgentReplyError, TurnAssemblyError) as exc:
            message = str(exc).replace("Agent01", agent_id)
            for secret in (ak, sk, token):
                if secret:
                    message = message.replace(secret, "[REDACTED]")
            result.error = message[:600]
        finally:
            result.latency_ms = int((monotonic() - started) * 1000)
        return result

    async def _answer(
        self, client: InvokeChatClient, session: str, prompt: str, meta: dict[str, Any]
    ) -> str:
        turn = TurnAssembler()
        async with aclosing(client.stream(session, self.user_id, {"query": prompt})) as stream:
            async for name, row in stream:
                request_id = row.get("request_id")
                if isinstance(request_id, str):
                    meta["request_id"] = request_id
                turn.feed(name, row)
                if turn.final_mode is not None:
                    meta["final_mode"] = turn.final_mode
                if name in (
                    EventType.ERROR,
                    EventType.ASK,
                    EventType.PAUSED,
                    EventType.INTERRUPT_RESULT,
                ):
                    error = row.get("error")
                    raise AgentReplyError(f"{name}: {error}" if isinstance(error, str) else str(name))
                elif name == EventType.TOOL_CALL or name == EventType.TOOL_RESULT:
                    tool = row.get("tool_call", {}) if name == EventType.TOOL_CALL else row
                    if isinstance(tool, dict):
                        meta["tools"].append(
                            {
                                key: value
                                for key, value in {
                                    "event_type": name,
                                    "name": tool.get("name")
                                    if name == EventType.TOOL_CALL
                                    else tool.get("tool_name"),
                                    "tool_call_id": tool.get("tool_call_id"),
                                }.items()
                                if isinstance(value, str)
                            }
                        )
        return turn.answer()
