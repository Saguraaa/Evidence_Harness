import asyncio
import sqlite3
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from contracts import Event
from harness.ports import Row, Statement

from .migrations import SCHEMA


class SQLiteRepo:
    def __init__(self, path: Path | str) -> None:
        self.path = str(path)
        self.changed = asyncio.Event()
        self.lock = asyncio.Lock()
        self.memory: sqlite3.Connection | None = None
        if self.path == ":memory:":
            self.memory = sqlite3.connect(self.path, check_same_thread=False)

    def connect(self) -> sqlite3.Connection:
        db = self.memory or sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def _access(self, sql: str, args: Sequence[Any], statements: tuple[Statement, ...]) -> list[Row]:
        db = self.connect()
        try:
            with db:
                if sql == "migration":
                    db.execute("PRAGMA journal_mode=WAL")
                    db.executescript(SCHEMA)
                    columns = {r[1] for r in db.execute("PRAGMA table_info(run_cases)")}
                    for field in ("mcp_session_id", "runtime_session_id"):
                        if field not in columns:
                            db.execute(f"ALTER TABLE run_cases ADD COLUMN {field} TEXT")
                elif sql:
                    return [dict(r) for r in db.execute(sql, args)]
                else:
                    for statement, params in statements:
                        db.execute(statement, params)
            return []
        finally:
            if self.memory is None:
                db.close()

    async def init(self) -> None:
        await self.query("migration")

    async def query(self, sql: str, args: Sequence[Any] = ()) -> list[Row]:
        async with self.lock:
            return await asyncio.to_thread(self._access, sql, args, ())

    async def write(self, *statements: Statement) -> None:
        async with self.lock:
            await asyncio.to_thread(self._access, "", (), statements)

    async def emit(self, event: Event, *statements: Statement) -> None:
        await self.write(
            *statements,
            (
                "INSERT INTO events(id,task_id,conversation_id,run_id,type,json) VALUES (?,?,?,?,?,?)",
                (
                    event.id,
                    event.task_id,
                    event.conversation_id,
                    event.run_id,
                    event.type,
                    event.model_dump_json(),
                ),
            ),
        )
        self.changed.set()

    async def events(self, since: str = "", conversation: str = "") -> list[Event]:
        rows = await self.query(
            "SELECT json FROM events WHERE seq > COALESCE((SELECT seq FROM events WHERE id=?),0) AND (?='' OR conversation_id=?) ORDER BY seq",
            (since, conversation, conversation),
        )
        return [Event.model_validate_json(row["json"]) for row in rows]

    async def wait(self, timeout: float) -> None:
        try:
            await asyncio.wait_for(self.changed.wait(), timeout)
        except TimeoutError:
            return
        self.changed.clear()

    async def notify(self) -> None:
        self.changed.set()
