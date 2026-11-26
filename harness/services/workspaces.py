import asyncio
import json
from pathlib import Path

from contracts import ErrorCode, iso
from harness.ports import DomainError, FolderPicker, Repo, Row

from .common import ident, one
from .observability import public_event


class Workspaces:
    def __init__(self, repo: Repo, picker: FolderPicker) -> None:
        self.repo, self.picker = repo, picker

    async def all(self) -> list[Row]:
        return await self.repo.query("SELECT * FROM workspaces ORDER BY last_opened_at DESC")

    async def pick(self) -> Row | None:
        path = await self.picker.pick()
        return await self.open(path) if path else None

    async def open(self, path: Path) -> Row:
        path = path.resolve()
        existing = await self.repo.query(
            "SELECT task_id,created_at FROM workspaces WHERE path=? ORDER BY last_opened_at DESC LIMIT 1",
            (str(path),),
        )
        fallback = existing[0] if existing else {"task_id": ident("ws"), "created_at": iso()}

        def marker() -> Row:
            target = path / ".evidence-harness" / "workspace.json"
            try:
                return json.loads(target.read_text(encoding="utf-8"))
            except FileNotFoundError:
                try:
                    target.parent.mkdir(exist_ok=True)
                    target.write_text(json.dumps(fallback), encoding="utf-8")
                except PermissionError:
                    return fallback
                return fallback
            except PermissionError:
                return fallback
            except ValueError as exc:
                raise DomainError(ErrorCode.BAD_REQUEST, "工作区标记不是有效 JSON") from exc

        info = await asyncio.to_thread(marker)
        row = {
            "task_id": info["task_id"],
            "path": str(path),
            "label": path.name or str(path),
            "created_at": info["created_at"],
            "last_opened_at": iso(),
        }
        await self.repo.write(
            (
                "INSERT INTO workspaces VALUES (?,?,?,?,?) ON CONFLICT(task_id) DO UPDATE SET path=excluded.path,label=excluded.label,last_opened_at=excluded.last_opened_at",
                tuple(row.values()),
            )
        )
        return row

    async def conversations(self, task_id: str) -> list[Row]:
        return await self.repo.query(
            "SELECT c.*,(SELECT r.status FROM runs r WHERE r.conversation_id=c.id ORDER BY r.started_at DESC,r.rowid DESC LIMIT 1) AS status FROM conversations c WHERE task_id=? ORDER BY created_at DESC",
            (task_id,),
        )

    async def create(self, task_id: str, title: str) -> Row:
        await one(self.repo, "SELECT task_id FROM workspaces WHERE task_id=?", task_id)
        row = {"id": ident("cv"), "task_id": task_id, "title": title, "created_at": iso()}
        await self.repo.write(
            (
                "INSERT INTO conversations(id,task_id,title,created_at) VALUES (?,?,?,?)",
                tuple(row.values()),
            )
        )
        return row

    async def view(self, ident: str) -> Row:
        workspace = await one(
            self.repo,
            "SELECT w.path FROM conversations c JOIN workspaces w ON w.task_id=c.task_id WHERE c.id=?",
            ident,
        )
        return {
            "messages": await self.repo.query(
                "SELECT * FROM messages WHERE conversation_id=? ORDER BY rowid", (ident,)
            ),
            "runs": await self.repo.query(
                "SELECT r.*, s.agentarts_session_id FROM runs r LEFT JOIN agent_sessions s ON s.id=r.agent_session_id WHERE r.conversation_id=? ORDER BY r.rowid",
                (ident,),
            ),
            "events": [
                public_event(e, workspace["path"]) for e in await self.repo.events(conversation=ident)
            ],
        }
