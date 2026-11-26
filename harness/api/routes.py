from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from contracts import (
    CaseSnapshot,
    Conversation,
    ConversationView,
    CreateConversation,
    Equivalence,
    Event,
    Graph,
    PerfRow,
    ResumeRequest,
    Run,
    SendMessage,
    Span,
    Workspace,
)
from harness.container import Container
from harness.ports import Row
from harness.services.perf import performance


def routes(c: Container) -> APIRouter:
    api = APIRouter(prefix="/api")

    @api.get("/workspaces", response_model=list[Workspace])
    async def workspaces() -> list[Row]:
        return await c.workspaces.all()

    @api.post("/workspaces/pick", response_model=Workspace | None)
    async def pick() -> Row | None:
        return await c.workspaces.pick()

    @api.get("/workspaces/{task_id}/conversations", response_model=list[Conversation])
    async def convs(task_id: str) -> list[Row]:
        return await c.workspaces.conversations(task_id)

    @api.post("/workspaces/{task_id}/conversations", response_model=Conversation)
    async def create(task_id: str, body: CreateConversation) -> Row:
        return await c.workspaces.create(task_id, body.title)

    @api.get("/conversations/{conversation_id}", response_model=ConversationView)
    async def view(conversation_id: str) -> Row:
        return await c.workspaces.view(conversation_id)

    @api.post("/conversations/{conversation_id}/runs", response_model=Run, status_code=202)
    async def start(conversation_id: str, body: SendMessage) -> Row:
        return await c.runs.start(conversation_id, body.query)

    @api.post("/runs/{run_id}/resume", response_model=Run, status_code=202)
    async def resume(run_id: str, body: ResumeRequest) -> Row:
        return await c.runs.resume(run_id, body)

    @api.post("/runs/{run_id}/stop", response_model=Run)
    async def stop(run_id: str) -> Row:
        return await c.runs.stop(run_id)

    @api.get("/runs/{run_id}", response_model=Run)
    async def run(run_id: str) -> Row:
        return await c.runs.row(run_id)

    @api.get("/events/{event_id}", response_model=Event)
    async def detail(event_id: str, full: bool = False) -> Event:
        return await c.observability.detail(event_id, full)

    @api.get(
        "/stream",
        responses={
            200: {
                "content": {
                    "text/event-stream": {
                        "schema": {
                            "type": "string",
                            "description": "SSE update containing an Event JSON payload",
                        }
                    }
                }
            }
        },
    )
    async def stream(request: Request, since: str = "") -> StreamingResponse:
        return StreamingResponse(
            c.observability.stream(request.headers.get("Last-Event-ID") or since),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @api.get("/runs/{run_id}/graph", response_model=Graph)
    async def snapshot(run_id: str) -> Graph:
        return await c.graphs.snapshot(run_id)

    @api.get("/workspaces/{task_id}/graph", response_model=Graph)
    async def graph(task_id: str) -> Graph:
        return await c.graphs.workspace(task_id)

    @api.post("/workspaces/{task_id}/graph/equivalence", response_model=Graph)
    async def equivalence(task_id: str, body: Equivalence) -> Graph:
        return await c.graphs.confirm(task_id, body.first, body.second)

    @api.get("/runs/{run_id}/spans", response_model=list[Span])
    async def spans(run_id: str) -> list[Span]:
        return await c.observability.spans(run_id)

    @api.get("/runs/{run_id}/cases", response_model=list[CaseSnapshot])
    async def cases(run_id: str) -> list[CaseSnapshot]:
        return await c.observability.cases(run_id)

    @api.get("/perf", response_model=list[PerfRow])
    async def perf(group: Literal["agent", "action", "scenario"] = "agent") -> list[PerfRow]:
        return await performance(c.repo, group)

    @api.get("/mode")
    async def mode() -> Literal["fake", "live"]:
        return c.settings.harness_mode

    return api
