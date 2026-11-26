# AgentArts 联调 Runbook（待前端审查通过后执行）

## 验证本地

`uv sync --python 3.11`，`npm --prefix web ci`，`./scripts/dev.ps1 -Seed`。不设置云端凭据。先审查普通会话、三类分析视图、证据卡片定位、性能页，以及切换和重新打开网页时的回放。

## 部署原 MCP（不编辑 MAS）

1. 在本仓库的 `.local/mas-build` 中准备构建上下文。把 MAS 的源码和运行所需 `schemas/core/adapters/agents/configs/storage` 以及 `service.py`、`mcp_server.py`、`requirements.txt` 原样复制到 `mas/`；不要复制 `.env`、`.venv`、`data/`、运行输出或缓存。把 `deploy/mas_mcp/Dockerfile` 复制到构建上下文根部。
2. 从该上下文执行 `docker buildx build --platform linux/arm64 -t <已有镜像仓库>/evidenceroute-mas:<版本> --push .`。通过现有资源创建/更新托管 MCP 运行时，配置 8000 端口和 `/mcp` POST。若需要新增付费资源，先停下确认。
3. 运行时的设置对照 MAS `.env.example`：`EVIDENCEROUTE_MODE=agentarts`、`EVIDENCEROUTE_DB`、`EVIDENCEROUTE_MAX_AGENT_CALLS`、`EVIDENCEROUTE_MAX_ROUNDS`、`AGENTARTS_API_BASE_URL`、`AGENTARTS_API_KEY`、`AGENTARTS_TIMEOUT`、`AGENTARTS_INVOKE_MODE`、`AGENTARTS_AGENT02_RUNTIME` 至 `AGENTARTS_AGENT07_RUNTIME`、`MCP_API_KEY`。凭据只填云端密钥配置或本机 `.env`，不入源码。
4. 在 `managed-er-orchestrator` 控制台挂载 MCP，保留现有子 Agent 配置。粘贴 `agent01_prompt_addendum.md`，不改 Agent02–07。

## 调用验证（只有用户批准之后）

- 将 `.env.example` 复制到 `.env`，填写 `HARNESS_MODE=live`、`RESEARCHER_ID`、AK/SK、`AGENT01_CHAT_URL`（完整 `/runtimes/managed-er-orchestrator/invocations/v1/chat/completions`）、`MAS_MCP_URL`（完整 `/mcp`）、`MAS_MCP_API_KEY` 和 `MAS_MCP_GATEWAY_AUTH`。
- `uv run python -m scripts.smoke_agent01 --live`：两轮同一会话。未显式开启 live 或缺凭据时不发送请求。
- 构建前端后运行 `uv run uvicorn harness.app:app --host 127.0.0.1 --port 8766 --timeout-graceful-shutdown 3`；用真实科研案例检查 `case_id`、执行轨迹、阶梯点和图谱。侧栏切换对话、关网页重开、重启后核对回放。不要混用 demo 与正式数据目录。
- 联调前后比较 MAS 全部文件清单与 SHA-256；本地 mock 的 `EVIDENCEROUTE_DB` 与缓存始终留在 MAS 目录之外。

## 待联调核实

1. Harness 与 Agent01 的 MCP 会话是否落到同一个实例。一直 `found:false` 时确认平台单实例，或经批准使用已有 SFS Turbo，共用 `EVIDENCEROUTE_DB`。
2. 同步 MCP 工具超时上限；必要时调低 `EVIDENCEROUTE_MAX_AGENT_CALLS`。
3. 外部入站 URL、`MAS_MCP_GATEWAY_AUTH=none|iam`、`X-API-Key` 和 `Mcp-Session-Id` 的透传。
4. 控制台 Agent01 的会话空闲超时配置到 60 分钟以上，并同步调整 Harness 阈值。
5. 旧会话实际错误或静默重建表现；据此校准 `SESSION_EXPIRED_PATTERNS`。
6. `chat.tool_call`、`chat.tool_result` 是否覆盖托管 MCP，工具名前缀，追问事件和 resume 的 status/source/answers 形状。Fake 只验证本地实现，不代表云端形状已核对。
7. 在控制台「日志」人工核对 session_id、request_id、user_id；Harness 不查询 Trace API。
8. 账号并发上限，参见 MAS 联调清单 F。
