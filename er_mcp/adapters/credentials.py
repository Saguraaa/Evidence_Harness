from dataclasses import dataclass, field
from datetime import UTC, datetime

import httpx

from contracts import ErrorCode
from contracts.errors import DomainError


@dataclass(frozen=True)
class EnvAkSkProvider:
    ak: str = field(repr=False)
    sk: str = field(repr=False)
    token: str | None = field(default=None, repr=False)

    def credentials(self) -> tuple[str, str, str | None]:
        return self.ak, self.sk, self.token


class AgencyStsProvider:
    """Runtime metadata contract from agentarts-sdk 0.1.11 MetadataProvider."""

    def __init__(self, *, transport: httpx.BaseTransport | None = None) -> None:
        self.transport = transport

    def credentials(self) -> tuple[str, str, str]:
        # Never forward metadata traffic through a proxy or follow a redirect.
        with httpx.Client(
            timeout=3, trust_env=False, follow_redirects=False, transport=self.transport
        ) as client:
            try:
                response = client.get("http://169.254.169.254/v1/metadata/securitykey")
                response.raise_for_status()
                data = response.json()
                ak, sk, token = data["access"], data["secret"], data["securitytoken"]
                expires = datetime.fromisoformat(data["expires_at"])
                if (
                    not all(isinstance(v, str) and v.strip() for v in (ak, sk, token))
                    or expires.tzinfo is None
                    or expires <= datetime.now(UTC)
                ):
                    raise ValueError
                return ak, sk, token
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                pass
        # Do not propagate upstream response text, headers or credential values.
        raise DomainError(ErrorCode.CONFIG, "无法取得有效的运行时委托临时凭据")
