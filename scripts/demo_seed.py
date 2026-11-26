import asyncio
from pathlib import Path

from harness.container import Container
from harness.settings import Settings


async def main() -> None:
    settings = Settings()
    if settings.harness_mode != "fake":
        raise SystemExit("demo_seed 仅允许在 fake 模式下运行")
    sample = (settings.data_dir / "workspaces" / "证据实验室").resolve()
    sample.mkdir(parents=True, exist_ok=True)
    container = Container(settings)
    await container.initialize()
    workspace = await container.workspaces.open(Path(sample))
    conversations = await container.workspaces.conversations(workspace["task_id"])
    if any(c["title"] == "小样本研究 · 证据核查" for c in conversations):
        return
    c = await container.workspaces.create(workspace["task_id"], "小样本研究 · 证据核查")
    await container.workspaces.create(workspace["task_id"], "复现计划 · 待讨论")
    run = await container.runs.start(
        c["id"], "这篇论文报告的方法在小样本条件下有性能提升。现有证据支持把它用于我们的研究任务吗？"
    )
    await container.runs.tasks[run["run_id"]]
    view = await container.workspaces.view(c["id"])
    if not any(e.type == "case.fetched" for e in view["events"]):
        raise SystemExit(f"未生成可审查的模拟案例：{view['runs'][-1].get('interrupted_reason')}")


if __name__ == "__main__":
    asyncio.run(main())
