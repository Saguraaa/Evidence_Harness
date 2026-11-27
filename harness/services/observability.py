from collections.abc import AsyncGenerator

from contracts import CaseSnapshot, Event, EventType, Span
from harness.events.redact import redact
from harness.ports import Repo

from .common import one


def public_event(event: Event, path: str, *, full: bool = False) -> Event:
    # Preserve streamed prose and questions; diagnostic text can be retrieved in full locally.
    limit = not full and event.type not in (EventType.DELTA, EventType.FINAL, EventType.ASK)
    return event.model_copy(update={"data": redact(event.data, path, limit=limit)})


class Observability:
    def __init__(self, repo: Repo) -> None:
        self.repo = repo

    async def detail(self, event_id: str, full: bool) -> Event:
        row = await one(
            self.repo,
            "SELECT e.json,w.path FROM events e JOIN workspaces w ON w.task_id=e.task_id WHERE e.id=?",
            event_id,
        )
        return public_event(Event.model_validate_json(row["json"]), row["path"], full=full)

    async def stream(self, offset: str) -> AsyncGenerator[str, None]:
        while True:
            batch = await self.repo.events(offset)
            if batch:
                locations = {
                    r["task_id"]: r["path"]
                    for r in await self.repo.query("SELECT task_id,path FROM workspaces")
                }
                for ev in batch:
                    offset = ev.id
                    safe = public_event(ev, locations.get(ev.task_id, ""))
                    yield f"id: {offset}\nevent: update\ndata: {safe.model_dump_json()}\n\n"
            else:
                yield ": keepalive\n\n"
                await self.repo.wait(10)

    async def for_run(self, run_id: str) -> list[Event]:
        row = await one(
            self.repo,
            "SELECT r.conversation_id,w.path FROM runs r JOIN conversations c ON c.id=r.conversation_id JOIN workspaces w ON w.task_id=c.task_id WHERE r.run_id=?",
            run_id,
        )
        return [
            public_event(e, row["path"])
            for e in await self.repo.events(conversation=row["conversation_id"])
            if e.run_id == run_id
        ]

    async def spans(self, run_id: str) -> list[Span]:
        values = {}
        for ev in await self.for_run(run_id):
            for span in ([ev.data["span"]] if ev.data.get("span") else []) + ev.data.get("steps", []):
                values[span["id"]] = Span.model_validate(span)
        return list(values.values())

    async def cases(self, run_id: str) -> list[CaseSnapshot]:
        return [
            CaseSnapshot.model_validate(ev.data["snapshot"])
            for ev in await self.for_run(run_id)
            if ev.type == EventType.FETCHED
        ]
