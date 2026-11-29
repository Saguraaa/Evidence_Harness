import argparse
import asyncio
import logging

from ulid import ULID

from agentarts_client.invoke_chat import InvokeChatClient
from agentarts_client.signing import V11Signer
from harness.settings import Settings

LOG = logging.getLogger(__name__)


async def main() -> int:
    parser = argparse.ArgumentParser(description="Approval-gated Agent01 IAM smoke test")
    parser.add_argument("--live", action="store_true", help="send a real AgentArts request")
    args = parser.parse_args()
    settings = Settings()
    if (
        not settings.agent01_chat_url
        or not settings.huaweicloud_sdk_ak
        or not settings.huaweicloud_sdk_sk
    ):
        LOG.error("缺少 AGENT01_CHAT_URL 或 HUAWEICLOUD_SDK_AK/SK；未发送请求。")
        return 2
    if not args.live or settings.harness_mode != "live":
        LOG.error("真实联调未启用：需 HARNESS_MODE=live 和显式 --live；未发送请求。")
        return 2
    signer = V11Signer(
        settings.huaweicloud_sdk_ak, settings.huaweicloud_sdk_sk, settings.agentarts_region
    )
    agent = InvokeChatClient(settings.agent01_chat_url, signer)
    session = f"ER-{ULID()}"
    for query in ("你好，请用一句话介绍你的职责。", "请重复刚才的职责，不要查询资料。"):
        final = False
        async for event, _ in agent.stream(session, settings.user_id, {"query": query}):
            if event == "chat.error":
                LOG.error("真实 Agent01 返回错误事件；可按会话 ID %s 检查控制台日志。", session)
                return 1
            if event == "chat.final":
                final = True
        if not final:
            LOG.error("未收到 chat.final；请查看控制台会话 %s。", session)
            return 1
    LOG.info("两轮均收到 chat.final；会话 ID：%s", session)
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        raise SystemExit(asyncio.run(main()))
    except Exception as exc:
        LOG.error("真实联调失败：%s", type(exc).__name__)
        raise SystemExit(1) from exc
