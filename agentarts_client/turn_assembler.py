from dataclasses import dataclass, field
from typing import Any

from contracts import EventType


class TurnAssemblyError(ValueError):
    pass


@dataclass
class TurnAssembler:
    """Assemble one InvokeChat reply from deltas, body final, usage, and completion marker."""

    _deltas: list[str] = field(default_factory=list)
    _content: str = ""
    final_mode: str | None = None
    _usage_seen: bool = False
    completed: bool = False

    def feed(self, name: str, row: dict[str, Any]) -> None:
        if name == EventType.DELTA:
            if self.final_mode is not None:
                raise TurnAssemblyError("正文 final 后收到 chat.delta")
            content = row.get("content")
            if not isinstance(content, str):
                raise TurnAssemblyError("chat.delta 缺少合法的 content")
            self._deltas.append(content)
        elif name == EventType.USAGE_SUMMARY and self.final_mode is not None:
            self._usage_seen = True
        elif name == EventType.FINAL:
            self._accept_final(row)

    def _accept_final(self, row: dict[str, Any]) -> None:
        if self.completed:
            raise TurnAssemblyError("重复的 chat.final 结束标记或正文")
        if "is_complete" in row:
            if row["is_complete"] is not True or "content" in row or "final_mode" in row:
                raise TurnAssemblyError("chat.final 结束标记必须为 is_complete:true 且不能携带正文")
            if self.final_mode is None:
                raise TurnAssemblyError("chat.final 结束标记之前未收到正文 final")
            if not self._usage_seen:
                raise TurnAssemblyError("chat.final 结束标记之前未收到 chat.usage_summary")
            self.completed = True
            return
        content, mode = row.get("content"), row.get("final_mode")
        if (
            not isinstance(content, str)
            or not isinstance(mode, str)
            or mode not in ("patch_segment", "append", "replace_turn")
        ):
            raise TurnAssemblyError("chat.final 缺少合法的 content 或 final_mode")
        if self.final_mode is not None:
            raise TurnAssemblyError("重复的 chat.final 正文")
        self._content, self.final_mode = content, mode

    def answer(self) -> str:
        if not self.completed:
            raise TurnAssemblyError("流结束前未收到 chat.final 结束标记")
        streamed = "".join(self._deltas)
        # append / replace_turn follow the API reference, but neither was observed live (未实测).
        if self.final_mode == "append":
            return streamed + self._content
        if self.final_mode == "replace_turn":
            return self._content
        # Live patch_segment final was empty; keep the streamed segment, which may exceed final's cap.
        return streamed or self._content
