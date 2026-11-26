import json
import logging
import re
from typing import Any

from contracts import iso

SECRET = re.compile(
    r"authorization|(?:^|[_-])(?:token|secret|password|api[_-]key|ak|sk)(?:$|[_-])", re.IGNORECASE
)
ABSOLUTE = re.compile(
    r"(?<![\w:/])(?:[A-Z]:[\\/]|\\\\)[^\n\r\"<>]+|(?<![\w:/])/(?:home|Users|tmp|var|mnt)/[^\n\r\"<>]+",
    re.IGNORECASE,
)


def redact(value: Any, workspace: str = "", limit: bool = True) -> Any:
    if isinstance(value, dict):
        return {k: "***" if SECRET.search(k) else redact(v, workspace, limit) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v, workspace, limit) for v in value]
    if isinstance(value, str):
        if workspace:
            for path in {workspace, workspace.replace("\\", "/")}:
                value = re.sub(re.escape(path), "<workspace>", value, flags=re.IGNORECASE)
        value = ABSOLUTE.sub("<workspace>", value)
        return value[:4096] + "…" if limit and len(value) > 4096 else value
    return value


class RedactedJson(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return json.dumps(
            {"timestamp": iso(), "level": record.levelname, "message": redact(record.getMessage())},
            ensure_ascii=False,
        )
