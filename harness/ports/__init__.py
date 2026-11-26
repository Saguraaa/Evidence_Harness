from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from typing import Any, Protocol

from contracts import CaseSnapshot, ErrorCode, Event

Row = dict[str, Any]
Statement = tuple[str, Sequence[Any]]


class DomainError(Exception):
    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code


class Agent01Client(Protocol):
    def stream(self, session: str, user: str, body: Row) -> AsyncIterator[tuple[str, Row]]: ...


class CaseDataSource(Protocol):
    async def status(self, case_id: str) -> str | None: ...
    async def result(self, case_id: str) -> CaseSnapshot: ...


class FolderPicker(Protocol):
    async def pick(self) -> Path | None: ...


class Repo(Protocol):
    async def init(self) -> None: ...
    async def query(self, sql: str, args: Sequence[Any] = ()) -> list[Row]: ...
    async def write(self, *statements: Statement) -> None: ...
    async def emit(self, event: Event, *statements: Statement) -> None: ...
    async def events(self, since: str = "", conversation: str = "") -> list[Event]: ...
    async def wait(self, timeout: float) -> None: ...
    async def notify(self) -> None: ...
