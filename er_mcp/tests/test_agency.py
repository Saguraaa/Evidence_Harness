from datetime import UTC, datetime, timedelta

import httpx
import pytest

from contracts.errors import DomainError
from er_mcp.adapters.credentials import AgencyStsProvider
from er_mcp.container import managed_agent
from er_mcp.settings import Settings


def test_agency_reads_fresh_credentials_per_signature() -> None:
    calls = []

    def reply(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "http://169.254.169.254/v1/metadata/securitykey"
        assert request.method == "GET" and "Authorization" not in request.headers
        calls.append(1)
        return httpx.Response(
            200,
            json={
                "access": "test-access",
                "secret": "test-secret",
                "securitytoken": f"test-token-{len(calls)}",
                "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
            },
        )

    provider = AgencyStsProvider(transport=httpx.MockTransport(reply))
    assert provider.credentials()[-1] == "test-token-1"
    assert provider.credentials()[-1] == "test-token-2"


@pytest.mark.parametrize(
    "status,body",
    [
        (302, {}),
        (403, {}),
        (200, {"access": "private-sample"}),
        (
            200,
            {
                "access": "private-sample",
                "secret": "private-sample",
                "securitytoken": "private-sample",
                "expires_at": "2000-01-01T00:00:00Z",
            },
        ),
    ],
)
def test_agency_fails_closed(status: int, body: dict[str, str]) -> None:
    provider = AgencyStsProvider(
        transport=httpx.MockTransport(lambda _: httpx.Response(status, json=body))
    )
    with pytest.raises(DomainError) as exc:
        provider.credentials()
    assert "private-sample" not in str(exc.value)


def test_agency_selected_without_static_keys() -> None:
    settings = Settings(
        er_credential_source="agency", er_user_id="test", huaweicloud_sdk_ak="", huaweicloud_sdk_sk=""
    )
    assert isinstance(managed_agent(settings).credentials, AgencyStsProvider)
