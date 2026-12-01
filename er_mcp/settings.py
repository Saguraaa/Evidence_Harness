from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", env_ignore_empty=True
    )

    er_agent_mode: Literal["managed_iam", "mock"] = "mock"
    er_credential_source: Literal["env", "agency"] = "env"
    agent02_chat_url: str = Field(default="", repr=False)
    agent03_chat_url: str = Field(default="", repr=False)
    agent04_chat_url: str = Field(default="", repr=False)
    agent05_chat_url: str = Field(default="", repr=False)
    agent06_chat_url: str = Field(default="", repr=False)
    agent07_chat_url: str = Field(default="", repr=False)
    huaweicloud_sdk_ak: SecretStr = SecretStr("")
    huaweicloud_sdk_sk: SecretStr = SecretStr("")
    huaweicloud_security_token: SecretStr = SecretStr("")
    agentarts_region: str = "cn-southwest-2"
    er_user_id: str = ""
    er_max_agent_calls: int = Field(default=10, ge=3, le=10)
    er_max_rounds: int = Field(default=8, ge=1)
    er_case_max_s: float = Field(default=1200, gt=0, le=1200)
    agent_timeout_s: float = Field(default=300, gt=0, le=1200)
    case_workers: int = Field(default=4, ge=1)
    run_sync_max_s: float = Field(default=840, gt=0, lt=900)
    wait_max_s: float = Field(default=50, gt=0, le=50)
    er_mcp_store_url: str = Field(default="sqlite:////tmp/er_mcp.db", repr=False)
    er_mcp_api_key: SecretStr = SecretStr("")

    def agent_urls(self) -> dict[str, str]:
        return {f"Agent0{i}": getattr(self, f"agent0{i}_chat_url") for i in range(2, 8)}
