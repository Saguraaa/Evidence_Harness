import re
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    harness_mode: Literal["fake", "live"] = "fake"
    localappdata: Path = Path.home()
    harness_data_dir: Path | None = None
    harness_demo_folder: Path | None = None
    researcher_id: str = "local-researcher"
    huaweicloud_sdk_ak: str = ""
    huaweicloud_sdk_sk: str = ""
    agentarts_region: str = "cn-southwest-2"
    agent01_chat_url: str = ""
    mas_mcp_url: str = ""
    mas_mcp_api_key: str = ""
    mas_mcp_gateway_auth: Literal["none", "iam"] = "none"
    agent01_idle_timeout_s: int = 900
    agent01_max_lifetime_s: int = 86400
    history_turns: int = 6
    session_expired_patterns: list[str] = ["session", "expired", "not found", "不存在", "过期"]
    case_poll_max_s: int = 1800
    fake_idle_s: float = 900
    fake_mode: str = "normal"
    fake_agent01_url: str = "http://127.0.0.1:8767/v1/chat/completions"
    fake_mcp_url: str = "http://127.0.0.1:8765/mcp"

    @property
    def data_dir(self) -> Path:
        return self.harness_data_dir or self.localappdata / "EvidenceHarness"

    @property
    def user_id(self) -> str:
        return re.sub(r"[^a-zA-Z0-9_-]", "_", self.researcher_id)[:64] or "researcher"
