from er_mcp.adapters.agents.managed_iam import ManagedIamAgent
from er_mcp.adapters.agents.mock import MockAgentAdapter
from er_mcp.adapters.credentials import AgencyStsProvider, EnvAkSkProvider
from er_mcp.adapters.store.sql import SqlCaseStore
from er_mcp.application.cases import CaseService
from er_mcp.application.runner import CaseRunner
from er_mcp.ports import AgentPort, CredentialProvider
from er_mcp.settings import Settings


def managed_agent(settings: Settings, deadline: float | None = None) -> ManagedIamAgent:
    if not settings.er_user_id:
        raise ValueError("managed_iam 模式需要 ER_USER_ID")
    provider: CredentialProvider
    if settings.er_credential_source == "agency":
        provider = AgencyStsProvider()
    else:
        ak = settings.huaweicloud_sdk_ak.get_secret_value()
        sk = settings.huaweicloud_sdk_sk.get_secret_value()
        if not ak or not sk:
            raise ValueError("env 凭据模式需要 AK/SK")
        provider = EnvAkSkProvider(
            ak, sk, settings.huaweicloud_security_token.get_secret_value() or None
        )
    return ManagedIamAgent(
        settings.agent_urls(),
        provider,
        settings.agentarts_region,
        settings.er_user_id,
        settings.agent_timeout_s,
        deadline=deadline,
    )


class Container:
    def __init__(self, settings: Settings) -> None:
        mock = settings.er_agent_mode == "mock"
        agent: AgentPort = MockAgentAdapter() if mock else managed_agent(settings)
        self.store = SqlCaseStore(settings.er_mcp_store_url)
        self.runner = CaseRunner(
            self.store,
            agent,
            mock_mode=mock,
            workers=settings.case_workers,
            max_calls=settings.er_max_agent_calls,
            max_rounds=settings.er_max_rounds,
            case_max_s=settings.er_case_max_s,
            agent_factory=None if mock else lambda deadline: managed_agent(settings, deadline),
        )
        self.cases = CaseService(
            self.store,
            self.runner,
            wait_max_s=settings.wait_max_s,
            run_sync_max_s=settings.run_sync_max_s,
        )

    def close(self) -> None:
        self.runner.close()
        self.store.close()
