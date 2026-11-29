from agentarts_client.invoke_chat import InvokeChatClient
from agentarts_client.signing import V11Signer
from harness.adapters.mas_mcp.mas_mcp_case_source import FakeCaseDataSource, MasMcpCaseSource
from harness.adapters.native.folder_picker import FixedFolderPicker, NativeFolderPicker
from harness.adapters.sqlite.repos import SQLiteRepo
from harness.ports import Agent01Client, CaseDataSource, FolderPicker, Repo
from harness.services.case_fetch import CaseFetch
from harness.services.graph import Graphs
from harness.services.observability import Observability
from harness.services.runs import Runs
from harness.services.workspaces import Workspaces
from harness.settings import Settings


class Container:
    def __init__(
        self,
        settings: Settings,
        *,
        repo: Repo | None = None,
        agent: Agent01Client | None = None,
        cases: CaseDataSource | None = None,
        picker: FolderPicker | None = None,
    ) -> None:
        self.settings = settings
        signer = V11Signer(
            settings.huaweicloud_sdk_ak, settings.huaweicloud_sdk_sk, settings.agentarts_region
        )
        self.repo = repo or SQLiteRepo(settings.data_dir / "harness.db")
        if settings.harness_mode == "fake":
            agent = agent or InvokeChatClient(settings.fake_agent01_url, None)
            cases = cases or FakeCaseDataSource(settings.fake_mcp_url)
        else:
            agent = agent or InvokeChatClient(settings.agent01_chat_url, signer)
            cases = cases or MasMcpCaseSource(
                settings.mas_mcp_url,
                settings.mas_mcp_api_key,
                signer if settings.mas_mcp_gateway_auth == "iam" else None,
            )
        if picker is None:
            picker = (
                FixedFolderPicker(settings.harness_demo_folder)
                if settings.harness_demo_folder
                else NativeFolderPicker()
            )
        self.workspaces = Workspaces(self.repo, picker)
        self.runs = Runs(
            self.repo, agent, CaseFetch(self.repo, cases, settings.case_poll_max_s), settings
        )
        self.graphs = Graphs(self.repo)
        self.observability = Observability(self.repo)

    async def initialize(self) -> None:
        await self.repo.init()
