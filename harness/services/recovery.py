import asyncio

from contracts import EventType, Span

from .runs import Runs


async def recover(runs: Runs) -> None:
    repo = runs.repo
    for item in await repo.query("SELECT run_id FROM runs WHERE status IN ('running','waiting')"):
        run = await runs.row(item["run_id"])
        events = await repo.events(conversation=run["conversation_id"])
        start = next(e for e in events if e.run_id == run["run_id"] and e.type == EventType.STARTED)
        await runs.finish(run, Span.model_validate(start.data["span"]), "interrupted", reason="shutdown")
    for item in await repo.query(
        "SELECT DISTINCT run_id FROM run_cases WHERE fetch_status IN ('pending','running')"
    ):
        run = await runs.row(item["run_id"])
        runs.track(run["run_id"], asyncio.create_task(runs.cases.fetch(run)))
