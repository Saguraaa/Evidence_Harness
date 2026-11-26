# EvidenceRoute Harness 首版实现方案（交给 Codex 执行）

2026-11-25。依据：`docs/harness_requirements.md`，以及只读参考仓库 `E:\impfile\imp\ICT\EvidenceRoute-MAS\EvidenceRoute-MAS`（下文简称 **MAS**），其中包括 `docs/algorithm_design_v02.md` 和 `docs/agentarts_integration_checklist.md`。

本文档是执行合同。凡是本文已经决定的事项，直接照做，不要重新论证，也不要加额外的防御层。只有遇到第 10 节列出的情况才停下来提问。其他未尽事项由你自行决定，记到 `docs/decisions_log.md`（每条一行：日期、决定、理由），然后继续推进。

**阅读顺序**：第 0～2A 节适用于全部工作；第 3～9 节是 **MVP**，本轮只做这些；第 12 节是**扩展项**，在用户确认 MVP 验收通过之前**不得开始**，也不要在 UI 中放占位。

---

## 0. 需求遗漏与已定决议

| # | 原需求遗漏/模糊点 | 决议 | 范围 |
|---|---|---|---|
| D13 | MVP 部署哪个 MCP | **原样部署 MAS 的 `mcp_server.py`**（5 个同步工具），挂载到 Agent01。原仓库任何文件都不改。 | MVP |
| D14 | Agent01 会话默认空闲 15 分钟超时、最长存活 24 小时，超时后上下文被清除；而一条对话可能隔几天才继续 | **会话代际自动接续**：一条对话可以对应多个平台会话，超时就开新会话并带上历史摘要，用户无感（见 4.4）。 | MVP |
| D15 | Harness 怎么拿到 case_id 和案例内部数据（原 MCP 同步执行，也没有关联机制） | **事后拉取**：从 Agent01 的 SSE 中识别 case_id，然后 Harness 作为 MCP 客户端调用原 MCP 的 `get_case_status / get_case_result` 拉取 trace 和账本（见 4.5）。 | MVP |
| D4 | 前端技术栈 | React 18 + Vite + TypeScript；ECharts 画瀑布图和阶梯图，Cytoscape.js 画图谱，构建产物由本地 FastAPI 托管。 | MVP |
| D11 | 关联标识 | 本地记录 `agentarts_session_id`、SSE `request_id`、`X-Hw-Agentgateway-User-Id`、`case_id`，供与平台 Trace（控制台「日志」页签）对照。 | MVP |
| D12 | 本地服务安全边界 | 只绑定 `127.0.0.1`，校验 Host/Origin 是否为本机来源。**不做登录、不做静态加密、不做多用户**。 | MVP |
| D1 | 云端访问不到本机，「执行途中补查」没写通道 | 新 MCP 内置桥接（长轮询），由本地服务主动拉取请求。 | 扩展 E0/E1 |
| D2 | MCP 需要异步执行和实时事件，但 MAS 仓库不许改 | 新写 MCP 外壳 `er_mcp`，只读 import MAS 的算法代码，用子类和包装器实现。 | 扩展 E0 |
| D3 | 任务长期记忆 | AgentArts 记忆库，`actor_id = f(researcher_id, task_id)`。 | 扩展 E4 |
| D5 | 「本地修改」指什么 | 通用文件编辑，删除一律软删除。 | 扩展 E1 |
| D6 | Docling | 本地 Docling MCP（stdio）为主，PyMuPDF 兜底。 | 扩展 E2 |
| D7 | 新 MCP 的共享状态 | 平台按 `Mcp-Session-Id` 把请求分到不同微虚拟机，状态放进华为云 RDS。 | 扩展 E0 |
| D8 | 「帮我检验」的相关性审核 | 用确定性规则，不用 LLM。 | 扩展 E1 |
| D9 | 运行如何绑定工作区 | 每轮生成 `run_token`，请求只按 token 路由；工作区绝对路径永不上云。 | 扩展 E0/E1 |
| D10 | 按原 case_id 继续 | 同一 case_id 下递增 revision。 | 扩展 E3 |

其他已确认事实：
- Agent01（Managed Agent `managed-er-orchestrator`）能在控制台挂载自定义 MCP。
- 平台托管的 MCP 只要求实现 `/mcp` POST，镜像为 ARM64，必须接受 `Mcp-Session-Id` 请求头。
- InvokeChat 的 `project_dir` 和 `files` 指**云端沙箱**的路径，Harness 不使用这两个字段。

---

## 1. 范围边界

### 1.0 MVP 与扩展项

**MVP 目标**：能正常向平台发起调用；前端所有图表正常显示。

| 编号 | MVP 内容 |
|---|---|
| C1 | 工作区：「＋」选目录、写 task_id 标记、重新打开即恢复；每个工作区可开多条对话，左栏列出。**只存元数据，不读写目录内的其他文件** |
| C2 | Agent01 InvokeChat：IAM V11 签名，处理全部 SSE 事件，多轮对话，ask_user_question 续接，会话代际自动接续；切换对话或关闭网页，后台运行照常继续 |
| C3 | 信封：只带 `history`，仅在开新会话时附上 |
| C4 | 案例数据拉取：识别 case_id，调用原 MCP 获取 trace 和账本，转成本地事件和 span，写入事件库，通过 SSE 推给前端，实现回放 |
| C5 | **全部图表**：分析区、调用树/瀑布图、步骤详情、状态向量阶梯图、资料图谱、资料图入口徽标、性能页（见第 6 节） |
| C6 | 重启恢复（精简版，见第 8 节） |
| C7 | Fake 环境：`fake_agent01`，以及以 mock 模式原样启动的 MAS 原 MCP（见 4.7） |

**扩展项**（详见第 12 节，MVP 不做）：

| 编号 | 内容 | 依赖 |
|---|---|---|
| E0 | 新 MCP 外壳 er_mcp：异步执行、实时事件、run_token、排队时间、RDS、租约；Agent01 改挂它 | RDS |
| E1 | 桥接 + 工作区工具 + fsguard + 权限矩阵 + 审批 UI + 发送记录 | E0 |
| E2 | Docling/PyMuPDF 解析、FTS5 检索、本地补查、来源策略、`ws:` 引文校验 | E1 |
| E3 | `continue_case` revision 续跑 | E0 |
| E4 | AgentArts 记忆库与跨工作区隔离 | — |
| E5 | 用系统默认程序打开本地原文 | E1 |
| E6 | 重启后自动发续接消息、InvokeChatInterrupt | — |

### 1.1 MVP 交付物
1. 本地服务 `harness/`（Python 3.11、FastAPI、asyncio、SQLite）。
2. 前端 `web/`：三栏布局，左为工作区/对话，中为聊天，右为分析区（调用树/瀑布图、状态阶梯图、资料图谱、JSON 详情）；另有性能页。
3. Fake：`fakes/fake_agent01.py`。
4. 脚本和文档：`scripts/dev.ps1`、`scripts/smoke_agent01.py`、`scripts/demo_seed.py`、`scripts/e2e_fake.py`、`docs/cloud_runbook.md`、`docs/agent01_prompt_addendum.md`。

### 1.2 不做的（不要自行加）
- **不改 MAS 仓库任何文件**，也不改 Agent02～07 的提示词、`ACTION_INSTRUCTIONS` 或运行时配置。MVP **不写任何新 MCP**，也不需要 RDS。
- 不读写工作区目录里的文件，`.evidence-harness/workspace.json` 除外。
- 不做登录/账号体系、多实例、静态加密、遥测上报、插件系统、国际化或移动端适配。
- 不训练模型，不做向量库。相似论断判定只用字符 n-gram。
- 不爬取任何网站，不调用文档里没列出的 AgentArts 接口字段；不确定的字段一律做成配置项。
- 不调平台观测（Trace）查询 API，只记录关联标识。
- 不追求测试覆盖率指标，每个模块写关键路径测试即可。

### 1.3 防过度防御条款
- **凭据缺失不是阻塞**：真实客户端照常实现，用 Fake 测通。真实路径未经联调的，在 Runbook 里标注「待联调」即可。
- 不加任何确认弹窗或二次校验，MVP 中没有需要用户审批的操作。
- 不写吞掉异常的 `try/except: pass`。错误要成为事件和 UI 上可见的状态，不要静默降级。
- localhost API 用 pydantic 模型校验就够了，不要再加速率限制、签名、CSRF token 等。
- 不要把「可能有风险」写成 TODO 然后跳过功能。按本文实现；本文没写的按常理实现，并记入 decisions_log。

---

## 2. 仓库结构（MVP）

```
Evidence_Harness/
  docs/      harness_requirements.md  implementation_plan.md  decisions_log.md  cloud_runbook.md  agent01_prompt_addendum.md
  contracts/ # 纯 pydantic 契约（见 A2）
  harness/
    app.py  container.py  settings.py
    api/          # 路由：workspaces、conversations、runs、events(SSE)、graph、perf
    services/     # runs（含会话代际）、case_fetch、span_builder、graph、perf、recovery
    ports/        # Agent01Client、CaseDataSource、FolderPicker、各 Repo
    adapters/
      agentarts/  vendor/apig_sdk/（从 MAS 复制）  invoke_chat.py
      mas_mcp/    mas_mcp_case_source.py   # 调用原 MCP 的 MCP 客户端
      sqlite/     repos.py  migrations.py
      native/     folder_picker.py
    events/  redact.py
    tests/
  web/       # React + Vite + TS
  fakes/     fake_agent01.py
  scripts/   dev.ps1  smoke_agent01.py  demo_seed.py  e2e_fake.py
```

`apig_sdk` 从 MAS **复制**到 `harness/adapters/agentarts/vendor/apig_sdk/`，复制不算修改原仓库。

---

## 2A. 架构约定（强制，违反即视为缺陷）

**A1 分层与依赖方向（只能自上而下依赖）**
- `api/`（只做参数解析和调用）→ `services/`（业务逻辑）→ `ports/`（接口）→ `adapters/`（实现）。
- 路由里不写业务逻辑；adapters 不得 import services；任何模块都不得 import `app.py`。
- 每个 port 都有「真实实现 + Fake 实现」，只在 `container.py` 里按配置组装一次。测试通过 container 注入 Fake。**不允许在业务代码里 `if fake:` 分支**。
- **`CaseDataSource` 是图表数据的唯一入口**：MVP 实现为 `MasMcpCaseSource`（调用原 MCP），E0 时再加 `ErMcpCaseSource`。图表和 span 构建只依赖这个 port 返回的统一结构，不得直接解析原 MCP 的响应格式。

**A2 共享契约**
- `contracts/` 包：纯 pydantic，不做任何 IO。MVP 需要的类型有 `Event`、`EventType`、`Span`、`CaseSnapshot`（trace 步骤、状态、claims、evidence、conflicts、evidence_ids_used、budget）、`StateVector`、`ErrorCode`。每个消息都带 `contract_version`。
- Bridge、Chunk、Snippet 等类型属于扩展项，MVP 不定义。
- 前端 TS 类型由 FastAPI 的 OpenAPI 生成（openapi-typescript），**不手写重复类型**。

**A3 真相源（每类数据只有一个主）**
- 案例数据以原 MCP 为准，本地只存副本，按 `(case_id, step)` 幂等 upsert。
- 工作区、对话、平台会话、运行、消息、事件：以 harness DB 为准。
- 图谱由事件和案例数据派生，可以重建；只有快照不可变。性能页只做查询，不建表。
- 前端不持有业务状态：服务端数据走「一条 SSE 事件流 + REST」（TanStack Query）；纯 UI 状态（面板开合、当前选中）放 Zustand。**运行中的状态一律靠事件更新，前端不轮询**。

**A4 事件**
- 事件只追加，不修改。界面上看到的任何运行时变化，都必须先成为一条事件。
- 新增事件类型的步骤是：在 `contracts.EventType` 加枚举值，再加处理器，没有别的路径。

**A5 并发模型**
- 单进程 asyncio。阻塞操作（sqlite、签名、子进程文件夹选择器）都用 `asyncio.to_thread` 包起来，不另开线程。SQLite 打开 WAL 模式。

**A6 错误、重试与幂等**
- 领域错误用带 `ErrorCode` 的异常类型，只在边界处转换：路由转成 `{code, message}` 加 HTTP 状态码。外部调用失败要记录为 `status=error` 的事件。
- **重试只允许出现在以下三处**，其余一律不重试：
  1. 会话过期：开新会话，把本轮**重放一次**（见 4.4）；
  2. 原 MCP 返回 `found:false`：按 5s、15s、45s 间隔共重试 3 次（见 4.5）；
  3. 原 MCP 的案例仍是 running：每 10s 查询一次状态，直到终态或超过 `CASE_POLL_MAX_S`。
- Agent01 调用不是幂等的，除第 1 条外不自动重发。

**A7 配置、ID、时间、日志**
- 只有一个 pydantic-settings 的 `Settings` 对象，代码中不得出现 `os.getenv`。
- ID 一律用「前缀 + ULID」：`ws_ / cv_ / as_ / run_ / ev_ / sp_`。case_id 保持 MAS 原格式（`ER-` 加 10 位十六进制）。
- 存储时间用 UTC ISO8601（精确到毫秒）；事件里同时带毫秒时间戳，供瀑布图使用。
- 日志用标准库 logging 输出 JSON 行，写到数据目录，挂脱敏过滤器（复用 `events/redact.py` 的规则）。不用 `print`。

**A8 代码与依赖**
- Python 用 ruff 加 mypy（不开 strict，但公开函数必须有类型注解）；TS 开 strict；测试用 pytest 和 vitest。
- MVP 依赖白名单：fastapi、uvicorn、httpx、pydantic、pydantic-settings、python-ulid、mcp（官方 Python SDK，用于调用原 MCP；用不顺手也可以直接发 JSON-RPC）；前端为 react、vite、typescript、echarts、cytoscape、@tanstack/react-query、zustand、openapi-typescript。白名单外的依赖要先记入 decisions_log 再引入。
- 前端按功能分目录：`features/{workspaces,chat,analysis/{trace,state,graph},perf}`。组件不直接调用 `fetch`，统一走生成的 API 客户端。

---

## 3. 云端 MCP（MVP：原样部署，不写代码）

- 部署对象：MAS 的 `mcp_server.py`，内容不改。Runbook 写明部署步骤，包括：构建 ARM64 镜像；环境变量照搬 MAS `.env.example`（`EVIDENCEROUTE_MODE=agentarts`、子 Agent 运行时名称、`MCP_API_KEY`）；在 Agent01 的控制台挂载这个 MCP。
- Dockerfile 和启动命令是**部署材料**，放在本仓库 `deploy/mas_mcp/`，在构建时把 MAS 目录复制进镜像，不往 MAS 目录写文件。
- 原 MCP 的 5 个工具：`run_eviroute_case`（同步，返回完整报告，第一个字段就是 `case_id`）、`get_case_status`、`get_case_result`（`result` 中包含 `execution_trace`、`evidence_ledger`、`claims`、`state`、`conflict_analysis`、`evidence_ids_used`、`budget_statistics`）、`get_evidence_detail`、`get_execution_trace`。

---

## 4. 本地服务（`harness`）

### 4.1 配置（`.env`，示例写入 `.env.example`）
- `RESEARCHER_ID`、`HUAWEICLOUD_SDK_AK/SK`、`AGENTARTS_REGION`（默认 cn-southwest-2）。
- `AGENT01_CHAT_URL`：完整的 `https://{gateway}/runtimes/managed-er-orchestrator/invocations/v1/chat/completions`。
- `MAS_MCP_URL`：托管原 MCP 的 `/mcp` 地址。
- `MAS_MCP_API_KEY`：对应原 MCP 的 `MCP_API_KEY`，以 `X-API-Key` 发送。
- `MAS_MCP_GATEWAY_AUTH=none|iam`：托管运行时的入站网关如果要求 IAM 签名，取 `iam`，用同一个 V11 签名器签名；具体以联调结果为准。
- `AGENT01_IDLE_TIMEOUT_S=900`、`AGENT01_MAX_LIFETIME_S=86400`、`HISTORY_TURNS=6`。
- `SESSION_EXPIRED_PATTERNS`：可配置的子串列表，默认 `["session", "expired", "not found", "不存在", "过期"]`，同一错误中同时命中 `session` 和另一个词才算匹配。
- `CASE_POLL_MAX_S=1800`。
- 数据目录为 `%LOCALAPPDATA%\EvidenceHarness\`，内含 `harness.db` 和日志。

### 4.2 工作区与对话
- 「＋」调用 `POST /api/workspaces/pick`，后端在子进程里用 tkinter `askdirectory`（窗口置顶）；失败则退回 PowerShell `FolderBrowserDialog`。
- 选定目录后，在 `<dir>/.evidence-harness/workspace.json` 写入 `{task_id, created_at}`；已存在则读出来。`task_id` 是稳定的任务标识，目录被移动后仍能恢复。目录不可写时，在中心库里按路径登记。
- 表：
  - `workspaces(task_id, path, label, created_at, last_opened_at)`
  - `conversations(id, task_id, title, created_at)`
  - `agent_sessions(id, conversation_id, agentarts_session_id, started_at, last_active_at, ended_reason[idle|max_lifetime|error|null])`
  - `runs(run_id, conversation_id, agent_session_id, status, request_id, started_at, ended_at, interrupted_reason)`
  - `messages(id, conversation_id, run_id, role, content, created_at)`
  - `run_cases(run_id, case_id, detected_by[tool_result|text], fetch_status[pending|running|fetched|unreachable], fetched_at)`

### 4.3 Agent01 调用（`adapters/agentarts/invoke_chat.py`）
- 签名方式照抄 MAS `agent02_managed_iam_check.py`：V11-HMAC-SHA256，`X-Sdk-Content-Sha256: UNSIGNED-PAYLOAD`。请求头 `X-Hw-Agentarts-Session-Id` 取当前平台会话的 id，`X-Hw-Agentgateway-User-Id` 取清洗后的 RESEARCHER_ID。
- 用 httpx 异步流解析 SSE，处理全部事件：`chat.delta / final / error / tool_call / tool_update / tool_result / processing_status / usage_metadata / usage_summary / context.usage / reasoning / ask_user_question / invocation_paused / interrupt_result / keepalive`。每个事件原样存入事件库；脱敏前的原始数据只存本地。
- `chat.ask_user_question`：在 UI 上按 questions/options 渲染，用户作答后用 ResumeRequestBody（request_id、status、source、answers）续接同一会话。
- 停止按钮在 MVP 中只断开本地流，并把运行标为 `interrupted(user)`；平台侧的中断属于扩展 E6。

### 4.4 会话代际
- 每轮开始前，满足以下任一条件就开新会话（新 session id 为 `"ER-" + ULID`，长度 ≤ 64）：
  - 当前会话 `now - last_active_at > AGENT01_IDLE_TIMEOUT_S - 60`；
  - `now - started_at > AGENT01_MAX_LIFETIME_S - 600`；
  - 本对话还没有会话。
- 开新会话时（对话的第一个会话除外），发给 Agent01 的 `query` = `<harness_context>{JSON}</harness_context>\n` + 用户原文。JSON 内容为 `history`：本对话最近 `HISTORY_TURNS` 轮的用户原文和最终回答（回答截断到 1500 字）、近期的 case_id 列表，并附一句说明「此为接续会话，历史仅供上下文」。前端只显示用户原文。
- 运行中收到 `chat.error`，且错误内容命中 `SESSION_EXPIRED_PATTERNS` 时：把旧会话的 `ended_reason` 记为 error，开新会话，带上 history 把本轮重放**一次**。重放后仍失败就如实报错。
- 每次切换会话都发 `session.rotated` 事件，在调用树里显示，聊天区不插入提示。

### 4.5 案例数据拉取（`services/case_fetch.py` + `MasMcpCaseSource`）
- **识别 case_id**，按以下顺序：
  1. `chat.tool_result` 中，`tool_name` 包含 `run_eviroute_case`（MCP 工具名可能带前缀）时，从 result 字符串里解析 JSON 取 `case_id`。result 被截断而无法解析时，退到第 2 步；
  2. 用正则 `ER-[0-9A-F]{10}` 扫描本轮所有 tool_result 以及 delta/final 的文本。
  - 第 1 步命中的记 `detected_by=tool_result`；只有第 2 步命中的记 `detected_by=text`，相关 span 标 `relation=inferred`。一轮里可能有多个 case_id，全部记录。
- **拉取**：拿到 case_id 后，调用原 MCP 的 `get_case_status`：
  - `completed`：调用 `get_case_result` 一次拿全数据（其中已包含 execution_trace，不必再调用 `get_execution_trace`）；
  - `running`：每 10s 查询一次，直到终态或超过 `CASE_POLL_MAX_S`。这对应 Agent01 侧工具调用超时、但 MAS 仍在执行的情况；
  - `found:false`：按 5s、15s、45s 间隔重试 3 次，仍为 false 就记 `case.unreachable` 事件，图表上显示「案例数据不可达」及原因提示（可能落在了不同实例，见 Runbook）。
- 调用原 MCP 时：`POST MAS_MCP_URL`，请求头包括 `Accept: application/json, text/event-stream`、`Content-Type: application/json`、`X-API-Key`；按需附加网关 IAM 签名。先发一次 `initialize`，再发 `tools/call`。优先读响应里的 `structuredContent`，没有就解析 `content[0].text`。
- **转换**（`services/span_builder.py`）：把 `get_case_result` 的结果转成 `CaseSnapshot`，再生成：
  - **case span**：父节点是 `run_eviroute_case` 的 tool span；看不到这个 tool span 时挂在 run 下，并标 `inferred`。起止时间取 tool_call 和 tool_result 的时间；看不到的话，取第一步的开始时间和最后一步的结束时间。
  - **step span**：每个 trace 步骤一个。`ended_at = trace.timestamp`，`started_at = timestamp - latency_ms`。附带 action、agent_id、reason、priority、success、summary。`queued_at` 一律为 null（未知）。
  - **state 点**：每步一个，取 `state_after`，时间为该步的 `ended_at`；另外在第一步的 `started_at` 处取 `state_before` 作为起点。
  - 发 `case.fetched` 事件，携带 CaseSnapshot。
- **案例执行中**：从 `run_eviroute_case` 的 tool_call 开始，显示一个进行中的 case span，前端实时显示已运行时长。看不到 tool_call 时，不显示进行中 span，等拿到数据后补画。

### 4.6 Agent01 侧的 span
- 本轮 run 是根 span。`tool_call` 到 `tool_result`（按 `tool_call_id` 配对）是 tool span；只有 `tool_update(status=error)` 的，记为失败。
- 每个 `usage_metadata` 是一个模型调用 span，`ended_at` 取事件到达时间，`started_at = ended_at - total_latency_ms`。
- `ask_user_question` 到用户作答之间，记一个「等待用户」span。

### 4.7 Fake 与开发环境
- `fakes/fake_agent01.py`：一个 FastAPI 服务，模拟 InvokeChat SSE（不校验签名，只检查头存在）。收到消息后按脚本推送 delta 和 tool_call，**真实调用本地启动的原 MCP 的 `run_eviroute_case`**，推送 tool_result（结果截断到 4096 字），最后推送 final（文本中包含 case_id）。它支持以下模式，由消息内容中的 `#模式名` 或启动参数控制：
  - `normal`；
  - `hide_tool_calls`：不推 tool_* 事件，只在文本中给出 case_id；
  - `session_expired`：对旧 session id 返回 chat.error；
  - `ask_user`：先发一次 ask_user_question，收到续接后继续；
  - `scenario=<四个场景之一>`。

  另外实现会话管理：同一 session id 记住历史，同时模拟空闲超时（可配置为几秒）。
- **原 MCP 在本地以 mock 模式原样启动**：`cwd=MAS_PATH`，执行 `python -m uvicorn mcp_server:app --port 8765`。环境变量要设：
  - `EVIDENCEROUTE_MODE=mock`（必须显式设置，因为 MAS 的 `load_dotenv` 不会覆盖已有的环境变量，否则可能读到 MAS 目录 `.env` 里的 agentarts 配置）；
  - `EVIDENCEROUTE_DB=<harness 临时目录>/mas_mock.db`；
  - `PYTHONDONTWRITEBYTECODE=1`（防止在 MAS 目录生成 `__pycache__`）；
  - `MCP_API_KEY=dev-key`。

  **任何情况下都不往 MAS 目录写文件。**
- `scripts/dev.ps1` 同时启动 harness、fake_agent01、原 MCP（mock）和 Vite（代理到 harness）。
- `scripts/demo_seed.py` 把一次 mock 运行的完整事件灌进本地库，供人工目视检查全部图表。

---

## 5. 权限矩阵

MVP 中没有本地文件操作，也不向云端发送资料，因此**没有审批流程**。权限模式的选择 UI 和矩阵属于扩展 E1（见第 12 节）。

---

## 6. 观测、状态与图谱（MVP 全部要做）

### 6.1 事件模型（本地）
- 表：`events(id, task_id, conversation_id, run_id, source[agent01|mas_mcp|local], type, span_id, parent_span_id, relation[observed|inferred], queued_at, started_at, ended_at, status, data_json)`。
- MVP 事件类型包括：Agent01 的全部 SSE 事件，以及 `session.rotated`、`case.detected`、`case.running`、`case.fetched`、`case.unreachable`、`run.started`、`run.finished`、`run.interrupted`。
- **不编造不存在的事件**。Skill、RAG 等只展示实际收到的事件。
- 推送：`GET /api/stream?since=<id>`（SSE）。前端按工作区和对话过滤。

### 6.2 右侧分析区
- 一轮里首次收到 tool 类事件或 `case.detected` 时自动展开。用户手动收起后，本轮只更新标题栏状态，不再自动展开。后台对话的事件只更新左栏徽标，不切换视图。
- **调用树和瀑布图**：执行段用实色；排队段为 null 时画斜纹并标「未知」（MVP 中所有步骤都是这种情况）；`inferred` 关系用虚线连接，并在悬停提示中说明。选中某步显示输入、输出、错误、路由理由（reason/priority），以及脱敏后的 JSON。
- **脱敏**（`events/redact.py`）：键名匹配 `authorization|token|secret|password|api_key|x-api-key|ak|sk` 的值替换为 `***`；本机绝对路径替换为 `<workspace>/相对路径`；长文本截断到 4KB，可以「展开」，展开内容只从本地取。
- **资料图入口徽标**：case 进行中显示「检索中」；拉取后证据数为 0 时显示「零命中」，否则显示「+N 证据」；不可达时显示「不可达」。新入口出现时不切换用户当前的标签页。

### 6.3 状态向量阶梯图
- 映射关系：`C=evidence_coverage, C_v=verified_evidence_coverage, Q=evidence_quality, Q_v=verified_evidence_quality, X=contradiction_level, K=condition_completeness, M=condition_match, R=decision_risk, U=uncertainty, D_c=claim_evidence_debt (+claim_debt_breakdown), N_u=unverified_evidence_count, N_r=rejected_evidence_count, H=human_review_required, B=remaining_calls`。
- 写代码前先对照 MAS `core/state_evaluator.py` 第 60～155 行确认映射；有出入以代码为准，并记入 decisions_log。
- `null` 显示成断点并标「未知」，不要补 0。
- 阶梯只在 state 点处跳变（见 4.5）。点击跳变点会联动高亮瀑布图里对应的 step，反之亦然。
- D_c 提供按论断展开的四项分解（E/V/K/X）。

### 6.4 资料图谱
- **节点**：`Source`（知识库 `source_id`，带 title 和 url）、`Excerpt`（quote 加页码/章节）、`Claim`、`Answer`（本轮回答）。
- **边**：
  - `excerpt_of`；
  - `supports / refutes / conditional`，取自证据的 stance；
  - `condition_mismatch`，取自 `conflict_analysis` 中经过校验的分类；
  - `cites`：从 Answer 指向 `evidence_ids_used` 中的证据，**只为账本中存在的 id 建立**；
  - `verified_by`：已核验证据指向它之前最近一次 `VERIFY_EVIDENCE` 步骤的 span，标 `inferred`。
- **快照**：每轮拉取完成时生成不可变快照 `graph_snapshots(run_id, json)`，同时合并进工作区累积图 `graph_nodes / graph_edges`。默认显示当前回答的快照，可以切换到累积图。
- **论断去重**：归一化文本（去空白、标点，统一大小写）完全相同就复用节点；字符 3-gram Jaccard ≥ 0.6 时只加一条 `similar` 虚线边，表示待确认。用户点「确认等价」后写入 `claim_equivalence`，展示时合并，但历史快照不改。
- **证据卡片**：显示标题、source_id、页码/章节、立场、核验状态与核验备注（`provenance.verification_note`），以及所属核验步骤，点击可跳到瀑布图。有 url 时，「打开原文」用浏览器打开；打开本地文件属于扩展 E5。
- **从回答定位**：聊天中每条回答下方有「依据」入口，点击打开该轮的分析区，并定位到对应的 case span、状态图和图谱快照。

### 6.5 性能页
基于本地事件，按 Agent（agent_id，以及 Agent01 的 tool 和模型调用）、动作（action）和场景（scenario）汇总调用量、失败率和耗时 p50/p90/p99。点击可进入具体运行。不另建统计表，直接查询事件库即可。

---

## 7. 记忆
MVP 不做，属于扩展 E4。MVP 的信封里只有 `history`。

---

## 8. 运行、并发与恢复（MVP 精简版）
- 每条运行是一个 asyncio Task。切换对话或关闭网页不影响运行。前端重连后按 `since` 补拉事件，这就是回放。
- 单工作区可以同时跑多条对话的运行，本地不加并发上限。
- 停止服务（Ctrl+C 或 SIGTERM）时，所有 running 的运行标为 `interrupted(shutdown)`。
- 重启恢复：对 `run_cases.fetch_status` 为 pending 或 running 的记录，重新执行 4.5 的拉取流程，补齐图表。Agent01 那一轮没收完的，保持 interrupted，UI 上提示「本轮在服务停止时中断」。自动发续接消息属于扩展 E6。

---

## 9. 里程碑与验收

### 9.1 MVP 里程碑

| 里程碑 | 内容 | 自动化验收（Fake 环境 + 原 MCP mock 模式） |
|---|---|---|
| M0 | 骨架、Settings、DB 迁移、`scripts/dev.ps1` | 四个进程都能启动，`/health` 正常 |
| M1 | InvokeChat 客户端、工作区/对话 UI、多轮对话、ask_user 续接、会话代际 | 两轮对话使用同一 session；`ask_user` 模式能续接；`session_expired` 模式与空闲超时都能自动开新会话、带上 history 并产生 `session.rotated` |
| M2 | case_id 识别、原 MCP 拉取、span 构建 | 4 个场景都能识别 case_id 并拉到数据；step span 数等于 trace 步数；`hide_tool_calls` 模式能从文本识别 case_id，并标 inferred；`found:false` 按策略重试后标为不可达（用错误 case_id 测试）；running 状态能轮询到 completed |
| M3 | 全部图表与分析区规则、性能页 | 每个图表都有 vitest 组件测试：喂固定事件数据，断言渲染的数据序列（不做截图比对）。阶梯图跳变点数等于 trace 步数，null 显示为断点；图谱节点和边能与账本对上；确认合并相似论断后历史快照不变；手动收起分析区后不再自动展开 |
| M4 | 精简恢复、并发、回放 | `scripts/e2e_fake.py`：同一工作区两条对话并发运行，各自的 case 数据不串；关闭网页再打开能回放；杀进程重启后能补拉数据 |
| M5 | `docs/cloud_runbook.md`、`docs/agent01_prompt_addendum.md`、`deploy/mas_mcp/`、`scripts/smoke_agent01.py`、`scripts/demo_seed.py` | 文档完整；smoke 脚本在缺凭据时给出明确提示后退出 |

**全部验收结束后的检查**：对比 MAS 目录在验收前后的文件清单和哈希，确认没有任何新增或修改，包括 `__pycache__` 和 `data/`。

### 9.2 MVP 对应的云端验收（用户按 Runbook 执行）
- 需求第 1 条：用 IAM 向真实 Agent01 完成普通问答，验证多轮会话和消息流。
- 需求第 2 条：部署原 MCP 并挂到 Agent01，跑通一个科研案例，核实关联标识。
- 需求第 3 条中「在前端从回答定位到调用、状态变化和证据」这一部分。
- 需求第 4 条中多对话、回放、重启、并发这几部分。
- 其余部分（本地补查、权限审批、记忆隔离、限定来源、同一案例续跑）随扩展项验收。

### 9.3 Runbook 必须列出的待联调核实项
1. 原 MCP 在多实例下是否可见：Harness 的会话与 Agent01 的会话可能落在不同微虚拟机，本地 SQLite 互相看不到，表现为 `found:false`。缓解办法有两种：把 `EVIDENCEROUTE_DB` 指向 SFS Turbo 共享挂载路径（原仓库已支持这个环境变量）；或者确认平台实际只有单实例。
2. Agent01 单次 MCP 工具调用的超时上限。原 MCP 同步执行整个案例，必要时在部署环境变量中调低 `EVIDENCEROUTE_MAX_AGENT_CALLS`。
3. Harness 能否从外部调用托管的原 MCP：地址、网关入站认证方式（决定 `MAS_MCP_GATEWAY_AUTH`），以及 `X-API-Key` 是否会被透传。
4. 在控制台把 Agent01 的会话空闲超时调到 60 分钟以上。
5. 会话过期后用旧 session id 请求的实际表现（报错内容，或静默重建），据此校准 `SESSION_EXPIRED_PATTERNS`。
6. `chat.tool_call / tool_result` 是否包含 MCP 工具调用，以及工具名的格式。
7. 平台 Trace 的人工对照以控制台「日志」页签为准，记录 session_id、request_id、user_id 是否可见。
8. 账号的实际并发上限（checklist F）。

---

## 10. 只有这些情况才停下来问

1. 发现**必须修改 MAS 仓库**才能实现某项功能（子类、包装和复制都不行时）。先说明原因和最小改动，等用户调整需求。
2. 需要新增**付费云资源**，或需要本文未列出的 AgentArts 接口。
3. 本文两处要求互相矛盾，且无法按「需求文档优先」原则取舍。
4. 准备开始任何扩展项时：**只有用户确认 MVP 验收通过后才能开始**。

其他情况（库的选择、UI 细节、命名、默认值、文档缺失的字段做成配置）一律自行决定，记入 `docs/decisions_log.md` 后继续。

---

## 11. Agent01 提示词增补（MVP 版，写入 `docs/agent01_prompt_addendum.md`，由用户在控制台粘贴）

- 用户消息开头如果有 `<harness_context>`，那是系统提供的历史上下文，不要复述给用户；其中的历史结论仅供参考，必须按本轮证据重新核对。
- 先判断场景。普通对话和简单的论文定位直接回答。属于四类科研场景（论文适用性、复现优先级、技术评审、论文冲突解释）时，调用 `run_eviroute_case`，不要自行模拟调度。只有在歧义会改变分析目标时才追问。
- **回答中必须保留 `case_id`**（格式为 `ER-` 加 10 位十六进制），并原样呈现 decision、claims、evidence_id、unresolved_questions。
- 不得把未核验的证据表述为已核验；不得编造论文、DOI、页码、引用或实验结果；证据不足时明确写「证据不足/需要人工复核」。

（E0/E1 版本的提示词，带 run_token、start_case/wait_case、workspace_*，见第 12 节。）

---

## 12. 扩展项详细设计（MVP 验收通过后才开始；以下内容在当时可以按 MVP 的实际情况调整）

### E0 新 MCP 外壳 `er_mcp`
- **目录**：`er_mcp/`，包括 `app.py`、`mas_import.py`（唯一允许 import MAS 的模块，禁止 monkeypatch）、`tools.py`、`case_runner.py`、`instrumented.py`、`bridge.py`、`source_policy.py`、`store.py`（SQLAlchemy Core：云端 RDS，开发用 SQLite）、`migrations.py`、`Dockerfile`、`build_bundle.py`。打包时把 MAS 的 `core/ schemas/ agents/ adapters/ storage/` 只读复制进镜像。
- **协议**：无状态 Streamable HTTP JSON-RPC，接受 `Mcp-Session-Id`，只开 `/mcp` POST，ARM64 镜像，监听 `0.0.0.0:8000`。tools/call 在线程池中执行。
- **工具**：
  - 保留原 5 个工具。`run_eviroute_case` 改为内部调用 start_case，最多等待 `SYNC_WAIT_S`；
  - `start_case(…, run_token?)`、`wait_case(case_id, timeout_s≤WAIT_MAX_S)`；
  - `continue_case(case_id, from_revision, run_token, note?)`（E3）；
  - `workspace_list/search/read/write_file/edit_file/move/delete(run_token, …)`（E1）；
  - `harness_bridge_poll(bridge_secret, harness_id, researcher_id, active_runs[], ack_seq, timeout_s≤25)`、`harness_bridge_reply(bridge_secret, request_id, result)`。

  run_token 未知或过期时，工具返回 `isError:true`。
- **带事件的编排**：
  - `InstrumentedOrchestrator(EviRouteOrchestrator)` 覆写 `_invoke`，发 `step.started/finished`，并保存 ledger 快照；覆写 `_trace`，先调 `super()`，再发 `state.snapshot`。
  - `InstrumentedAdapter` 包装 MAS 的适配器，负责本地补查（E2）、等待语义（`OFFLINE_WAIT_S` / `APPROVAL_WAIT_S`，结果类型为 `ok|no_match|denied|offline_timeout|approval_timeout|error`）和来源策略强制执行（E2）。
  - 事件结构：`{seq, case_id, revision, run_token, span_id, parent_span_id, type, ts, data}`，类型包括 `case.queued/started/awaiting/finished`、`step.started/finished`、`state.snapshot`、`bridge.request/result`、`evidence.filtered`。
- **存储**（共享 RDS）：
  - 表：`cases(case_id, revision, status, task_json, result_json, partial_json, run_token, lease_owner, lease_expires_at, …)`、`case_events(seq 自增, …)`、`runs(run_token, binding_json, harness_id, expires_at)`、`bridge_requests(id, run_token, harness_id, kind, payload_json, status, result_json, …)`、`harnesses(…)`。
  - 任何实例都能响应任何请求，长等待靠轮询数据库实现；认领请求用条件更新。
  - 案例租约：每 10s 续期一次，有效期 30s。过期的案例标为 interrupted，不自动接管。
  - 测试：两个进程共享同一个库。
- **Harness 侧**：新增 `ErMcpCaseSource`，实现 `CaseDataSource`，排队时间从此有真实值；`bridge_client` 常驻长轮询，网络错误时指数退避，最长 30s。
- 相应的关联标识再增加 `run_token`、`revision`、`seq`。

### E1 桥接、工作区工具与权限
- `fsguard.resolve_in_workspace(root, rel)`：`Path.resolve` 后检查 `is_relative_to`，并拒绝 `.evidence-harness` 内的路径。**所有文件操作只调用这一个函数**。
- 通用文件编辑：列目录、读、写、精确替换、移动、删除；删除一律软删除，移入 `.evidence-harness/trash/`。
- 权限模式以工作区为单位，在运行开始时固化到 run 上。权限矩阵如下，这是唯一的确认规则来源：

| 操作 | 帮我检验 | 手动检验 | 完整权限 |
|---|---|---|---|
| 本地列目录/检索/读取（不发送） | 自动 | 自动 | 自动 |
| 发送片段（每段 ≤ SNIPPET_MAX_CHARS，来自来源策略内文件） | 自动 | 批量展示片段，用户逐条勾选后发送 | 自动 |
| 发送整份文件或超长内容 | 逐文件确认 | 批量确认 | 自动 |
| 新建/写入/替换编辑 | 展示 diff 后确认 | 展示 diff 后确认 | 自动执行并记录 |
| 移动/删除（软删除） | 确认 | 确认 | 自动执行并记录 |
| 路径越界、目标在 `.evidence-harness` 内、run_token 无效、运行已结束 | 拒绝 | 拒绝 | 拒绝 |

- 「帮我检验」的相关性审核用确定性规则：请求带有活动运行的 run_token，目标在来源策略内，路径通过边界检查。
- 表：`approvals`（重启后恢复显示）、`file_ops`、`sent_items(rel_path, file_sha256, mtime, pages, section, chars, full_file, approval, …)`。
- 信封增加 `run_token`、`workspace_label`、`permission_mode`、`source_policy`、`attachments`。工作区绝对路径永不上云。

### E2 解析、检索、本地补查与来源策略
- Docling MCP（stdio，用官方 `mcp` SDK；启动时调 `tools/list` 确认工具名，记入 decisions_log），失败或缺页码时退到 PyMuPDF；docx 用 python-docx。输出统一成 `Chunk{doc_sha256, rel_path, page, section, kind, text, bbox?}`，按 `(rel_path, sha256)` 缓存。附 `scripts/docling_eval.py` 对比两者质量。
- 检索用 SQLite FTS5（trigram），按 task_id 分库，文件变化时增量重建。
- 本地补查：在 `SEARCH_SUPPORT / SEARCH_COUNTER / VERIFY_EVIDENCE` 之前，通过桥接发起 `search`，把返回的片段放进 `context["ledger"]["local_materials"]` 的副本。
- 来源策略 `{workspace, knowledge_base, files}` 整轮固化。不在策略内的证据剔除，并发 `evidence.filtered`。`ws:` 证据的 quote 必须是本 case 实际发送过的某个片段的子串，否则视为伪造剔除。通过的证据补全 provenance。
- **已知风险**：Agent02～07 的提示词没要求读取 `local_materials`，它们可能忽略这些片段。到时由用户决定是否给 Agent04 的提示词补一句。

### E3 revision 续跑
同一 case_id 下递增 revision。`DECOMPOSE_CLAIMS` 直接重放上一版的论断；本 revision 第一次 `SEARCH_SUPPORT` 时，把上一版的证据（保留核验状态）并入检索结果。方法审查、数据审查和冲突结论不继承。`from_revision` 用于防止重复续跑。

### E4 AgentArts 记忆库
- `MemoryProvider.search/write`；`actor_id = "er-" + sha256(f"{researcher_id}|{task_id}")[:40]`。
- 用 V11 签名调用 `POST {MEMORY_BASE_URL}{MEMORY_PATH_PREFIX}/{space_id}/memories/search`（参数 `query, actor_id, top_k, only_actived`）和 `…/memories`（参数 `content≤16000, strategy_type:"semantic", strategy_id, actor_id, session_id, meta`）。路径前缀做成可配置，因为文档中同时出现 `/v1/core/spaces` 和 `/v1/spaces`。
- 每轮开始前召回，结果放进信封，并标注「历史结论，须重新核对」；每轮结束后写入一条摘要。另实现 `FakeMemoryProvider`（SQLite）供测试。
- 需要用户提供：记忆库的认证方式、space_id、strategy_id，以及 Agent01 是否已接记忆库（避免重复写入）。

### E5 打开本地原文
本地文件用 `os.startfile`，只允许工作区内的文件；证据卡片显示文件版本（sha 前 8 位与 mtime）和发送记录。

### E6 自动续接与平台中断
重启后，如果案例已完成而 Agent01 那一轮没收到 final，就自动发续接消息（走会话代际）。停止按钮调用 InvokeChatInterrupt（参数需要用户提供文档）。

### E0/E1 版 Agent01 提示词增补
- 调用 `workspace_*`、`start_case`、`continue_case` 时，必须原样传入 `<harness_context>` 中的 `run_token`。
- 科研场景改用 `start_case`，再循环调用 `wait_case` 直到终态。
- `awaiting` 或核验备注提示「无法访问原文」时，自行决定：请求本地资料后 `continue_case`、询问用户，或在回答中说明局限。
- `memory` 中的条目只能作为线索，不得直接引用为证据。
