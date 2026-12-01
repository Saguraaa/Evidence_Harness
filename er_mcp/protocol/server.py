import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from er_mcp.container import Container
from er_mcp.diagnostics import log_safe_exception
from er_mcp.settings import Settings

from .auth import authorized
from .tools import build_tools

LOG = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        selected = settings if settings is not None else Settings()
        container = await run_in_threadpool(Container, selected)
        app.state.api_key = selected.er_mcp_api_key.get_secret_value()
        app.state.runner = container.runner
        app.state.tools = build_tools(container.cases)
        try:
            yield
        finally:
            await run_in_threadpool(container.close)

    app = FastAPI(title="EvidenceRoute MCP", lifespan=lifespan)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ping")
    async def ping(request: Request) -> dict[str, str]:
        return {"status": "HealthyBusy" if request.app.state.runner.running_count() else "Healthy"}

    @app.post("/mcp")
    async def mcp(request: Request) -> Response:
        if not authorized(request.app.state.api_key, request.headers.get("authorization", "")):
            return JSONResponse({"error": "Unauthorized"}, status_code=401)
        accepted = {
            part.split(";", 1)[0].strip().lower()
            for part in request.headers.get("accept", "").split(",")
        }
        if not {"application/json", "text/event-stream"} <= accepted:
            return JSONResponse(
                {"error": "Accept must include application/json and text/event-stream"}, status_code=406
            )
        try:
            packet = await request.json()
        except (ValueError, UnicodeError):
            return rpc_error(None, -32700, "Parse error", status_code=400)
        if (
            not isinstance(packet, dict)
            or packet.get("jsonrpc") != "2.0"
            or not isinstance(packet.get("method"), str)
        ):
            return rpc_error(None, -32600, "Invalid request", status_code=400)
        method, request_id = packet["method"], packet.get("id")
        if "id" not in packet:
            return Response(status_code=202)
        if not isinstance(request_id, (str, int)) or isinstance(request_id, bool):
            return rpc_error(None, -32600, "Invalid request ID", status_code=400)
        params = packet.get("params", {})
        if not isinstance(params, dict):
            return rpc_error(request_id, -32602, "Invalid params")
        tools = request.app.state.tools
        result: dict[str, Any]
        if method == "initialize":
            result = {
                "protocolVersion": "2025-03-26",
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "EvidenceRoute MCP", "version": "0.1.0"},
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {
                "tools": [
                    {
                        "name": name,
                        "description": tool.description,
                        "inputSchema": tool.schema.model_json_schema(),
                    }
                    for name, tool in tools.items()
                ]
            }
        elif method == "tools/call":
            name, args = params.get("name"), params.get("arguments", {})
            if not isinstance(name, str) or name not in tools or not isinstance(args, dict):
                return rpc_error(request_id, -32602, "Unknown tool or invalid arguments")
            try:
                output = await run_in_threadpool(tools[name].call, args)
                result = {
                    "content": [{"type": "text", "text": json.dumps(output, ensure_ascii=False)}],
                    "structuredContent": output,
                    "isError": False,
                }
            except ValidationError:
                result = {
                    "content": [{"type": "text", "text": "Invalid tool arguments"}],
                    "isError": True,
                }
            except ValueError as exc:
                log_safe_exception(LOG, "MCP tool rejected arguments", exc)
                result = {
                    "content": [{"type": "text", "text": "Invalid tool arguments"}],
                    "isError": True,
                }
            except Exception as exc:  # noqa: BLE001 - Keep diagnostics server-side.
                log_safe_exception(LOG, "MCP tool execution failed", exc)
                result = {
                    "content": [{"type": "text", "text": "Tool execution failed"}],
                    "isError": True,
                }
        else:
            return rpc_error(request_id, -32601, "Method not found")
        return JSONResponse({"jsonrpc": "2.0", "id": request_id, "result": result})

    return app


def rpc_error(
    request_id: str | int | None, code: int, message: str, *, status_code: int = 200
) -> Response:
    return JSONResponse(
        {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}},
        status_code=status_code,
    )


app = create_app()
