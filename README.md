# EvidenceRoute Harness

## 本地审查（不使用 AgentArts）

```powershell
uv sync --python 3.11
npm --prefix web ci
./scripts/dev.ps1 -Seed
```

打开 `http://127.0.0.1:5173`，在「证据实验室」选择「小样本研究 · 证据核查」。从回答下方的「依据」进入调用轨迹，再切换状态向量和资料图谱；左侧「性能概览」可以按 Agent、动作和场景查看统计。左侧「＋」也可以选择真实本地目录，仅写工作区标记。

本地示例来自 MAS 原 MCP 的 mock 模式，不代表真实文献检索结果。`#ask_user`、`#hide_tool_calls`、`#session_expired` 可以演示追问、无工具事件、会话过期。用 `#scenario=technical_review` 等选择 mock 场景。

`npm --prefix web run build` 后也可运行 `./scripts/dev.ps1 -Seed -Built`，打开 `http://127.0.0.1:8766` 查看 FastAPI 托管的构建版。

真实 AgentArts 调用和云端部署必须等界面审查通过，步骤见 `docs/cloud_runbook.md`。
