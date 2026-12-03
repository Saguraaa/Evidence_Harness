# 下一阶段执行指引：真实 AgentArts 平台联调

2026-11-27。读者是 Codex，任务是**陪同用户一步步完成真实平台联调**：替用户执行能在本地执行的命令和代码修改；需要用户操作控制台、填写凭据或做判断时，给出明确的操作说明，然后等待用户结果。

本文是执行合同，和 `docs/implementation_plan.md` 配套使用（架构约定见其第 2A 节，停止条件见其第 10 节）。云端操作细节以 `docs/cloud_runbook.md` 为准，本文不重复写，只规定顺序、检查项和判定标准。每完成一个检查项，就在本文对应的 `[ ]` 打勾，并在「联调记录」一节写下实测结果。

---

## 0. 联调前基线（2026-11-27 的历史记录）

- MVP 和四批改进已完成本地验收，并已提交到分支 `feat/official-invokechat-and-analysis-ui`（未 push）。改进内容如下：
  - 只认官方 InvokeChat 格式；
  - 修复了最终回答截断和时钟对齐问题，可以从截断的工具结果中识别 case_id；
  - 调用树 + 瀑布图 + 并行标注；
  - 调用图；
  - 宽屏模式；
  - 状态向量小图组；
  - 图表颜色改用 CSS 变量；
  - 资料图谱改为分层网状布局，并加入聚焦模式。
- 自动化检查最近一次全部通过：Python 31 项、前端 72 项、构建、端到端测试（含并发工具调用、权限审批），以及 MAS 原仓库哈希比对。
- 本地界面验收已由用户完成，**本轮不再做界面验收**。联调中如果发现界面问题，记下来交给用户决定。
- 真实 AgentArts **一次都还没调用过**。目前所有通过的测试都基于模拟 Agent01，只能证明「本地实现符合官方文档」，**不能证明「云端的实际行为符合官方文档」**。
- 原仓库 `E:\impfile\imp\ICT\EvidenceRoute-MAS\EvidenceRoute-MAS` 不允许做任何修改。

开始前请执行一次下面的命令，确认基线是好的。任何一项失败，都要先修复再往下走：

```powershell
uv run ruff format --check . ; uv run ruff check . ; uv run mypy harness contracts fakes
uv run pytest -q
npm --prefix web run format:check ; npm --prefix web test ; npm --prefix web run build
```

2026-11-27 基线实测：7 项全部通过。Ruff 格式（38 个文件）、Ruff lint、mypy（27 个源文件）、pytest（31 项）、前端格式、Vitest（72 项）和生产构建均通过；Vite 有非阻塞的包体积警告。未发送云端请求。

---

## 硬约束（全程有效）

1. **只有一种接口格式**，就是官方格式。不写兼容层，也不写「多个字段名挨个试」的回退代码。如果真实平台返回的结构和官方文档不一致，就按实测结构**同时修改**这三处：生产代码、`harness/tests/fixtures/invoke_chat_official.py`、`fakes/fake_agent01.py`，再在 `docs/decisions_log.md` 里写明「实测与文档不一致：……」。测试和生产必须始终使用同一种格式。
2. **凭据不进聊天，也不进仓库**。AK/SK、API Key、运行时地址里的敏感部分，都由用户在本机 `.env` 或云端控制台自己填写。Codex 不索要、不打印、不复述这些值。日志和报错信息里如果出现凭据，必须先脱敏再展示。
3. **不修改 MAS 原仓库**。部署时只复制它，不编辑。联调前后各用 `scripts/mas_manifest.py` 做一次哈希比对。
4. **涉及费用或对外影响的动作，执行前必须得到用户明确同意**。包括：新开付费云资源、推送镜像、创建或更新运行时、修改 Agent01 控制台配置、第一次发真实请求。
5. **不要用 `run_in_background` 托管长期运行的开发服务**。请用户在自己的终端里运行 `./scripts/dev.ps1`。原因：上一次托管的服务在内存不足时被系统回收，页面随之打不开。
6. **改前端后页面突然空白**，先请用户按 Ctrl+Shift+R 强制刷新。如果还是空白，重启 Vite。这种情况通常是热更新缓存了改到一半的文件，不是代码有问题。判断方法：用无头浏览器读控制台报错。

---

## 联调步骤

按顺序执行。每一小步都要满足「通过标准」才能进入下一步。不通过时，按「失败时」的说明处理；处理不了的，停下来告诉用户。

### 3.1 准备（用户操作，Codex 给出清单）
- [x] 用户把 `.env.example` 复制为 `.env`，并在本机填写：`HARNESS_MODE=live`、`RESEARCHER_ID`、`HUAWEICLOUD_SDK_AK/SK`、`AGENTARTS_REGION`、`AGENT01_CHAT_URL`（完整的 `.../runtimes/managed-er-orchestrator/invocations/v1/chat/completions`）。MCP 相关的字段等 3.3 完成后再填。
- [x] 联调使用**单独的数据目录**（例如把 `HARNESS_DATA_DIR` 指向 `.local/live/`），不要和演示数据混在一起。
- [x] 已执行 `scripts/mas_manifest.py`，联调前的 MAS 哈希快照保存在 `.local/mas-live-before.json`（3,398 个文件，供 3.6 比对；未改动 MAS）。

2026-11-27：已离线核对 live 配置、必填字段、独立数据目录 `.local/live/` 和 MAS 基线快照；MCP 配置留待 3.3。尚未验证 IAM 权限或端点连通性，未发真实请求。

### 3.2 验收第 1 条：普通多轮对话（第一次发真实请求，执行前必须得到用户同意）
- 运行 `uv run python -m scripts.smoke_agent01 --live`。脚本会在同一个会话里连续问两句。
- **通过标准**：两轮都收到 `chat.final`，并且两轮使用同一个 session。
- **必须核对的接口实测项**（逐项写进「联调记录」）：
  - [x] SSE 的帧结构：是否有 `id:` 和 `event:` 行，`data` 里是否带 `event_type`，`data` 是否被外层再包一层。
  - [x] `chat.delta`、`chat.final` 的字段，`final_mode` 的实际取值，以及 final.content 是否为空或被截断。
  - [x] `chat.usage_metadata` 是否按 `metadata.usage_metadata.model_name` 和 `metadata.total_latency_ms` 嵌套。
  - [ ] `chat.processing_status`、`chat.usage_summary`、`keepalive` 是否出现，字段是否和文档一致。
  - [x] 出错时 `chat.error` 的字段名是否为 `error`。
- 接着用 Harness 页面跑一次普通对话：启动 live 模式的 harness（runbook 里有命令，前端用构建版），确认页面上能看到回答、调用轨迹里能看到模型调用的耗时和模型名。
- **失败时**：
  - HTTP 401/403：多半是签名、地区或 AK/SK 有问题。先核对 `AGENTARTS_REGION`，以及签名时是否带了 `X-Sdk-Content-Sha256: UNSIGNED-PAYLOAD`。
  - 字段和文档不一致：按硬约束第 1 条，三处一起修改。
  - 帧解析报「没有事件名」或「不是 JSON」：把原始帧经过脱敏后的样例记下来，按实测结构修改解析逻辑。

### 3.3 托管新版 er_mcp 并通过 Skill 接入（云端动作逐项先获批准）

> **2026-11-29 更新：本节由 [新版 MCP 设计](er_mcp_design.md) §6 和 [Skill 接入指引](skill_integration_guide.md) 阶段 A～F 取代。** Managed Agents 不直接挂载 MCP。完成 §6.0～6.3 后才按阶段 A 托管新版 er_mcp 镜像；旧版 MAS 镜像不再用于部署。Agent01 通过 Skill 的 `bash` 调用 er_mcp。阶段 B 的本地 Harness 认证和 bash 案例识别、阶段 C 的无凭据 Skill 源码提前到 §6.3 前完成；云端部署、打包上传和发布顺序不变。3.4 的「`run_eviroute_case` 工具节点」相应以「科研案例（bash）工具节点」验收。

### 3.4 验收第 2 条：真实科研案例
- 在 Harness 页面发一个真实的科研问题，例如论文适用性场景，最好附上论文标题和任务条件。
- **通过标准**（逐项核对，写进记录）：
  - [ ] 回答里包含 `case_id`；
  - [ ] 调用树里，`run_eviroute_case` 的工具调用节点下面挂着案例节点和它的全部步骤，关联方式是 **observed**（如果是 inferred，就说明没有从工具结果中识别出 case_id，要查原因）；
  - [ ] 案例步骤数等于 MAS 执行轨迹的步数；阶梯图的跳变点数等于步数；未知值显示为断点；
  - [ ] 资料图谱里的证据片段数等于账本里的证据条数，引用关系只指向账本中存在的证据；
  - [ ] 从回答下方的「依据」能定位到对应的调用、状态和证据。
- **必须核对的接口实测项**：
  - [ ] `chat.tool_call` 和 `chat.tool_result` 是否包含托管 MCP 的调用，工具名的实际格式是什么（有没有前缀）；
  - [ ] `tool_result.result` 是否被截断到 4096 字，`"case_id": "ER-…"` 是否在截断范围之内；
  - [ ] 案例执行期间，Agent01 那边的工具调用会不会超时；如果超时，Harness 的轮询能否等到案例完成；
  - [ ] 如果 Agent01 发起了追问或权限审批：`source`、`questions` 的实际结构，以及 resume 请求能否被平台接受。
- **失败时**：
  - 一直返回 `found:false`，页面显示「案例数据不可达」：多半是平台多实例导致 Harness 查询落到了另一个实例。按 runbook「联调实测结论」第 1 条处理（确认是否单实例，或经用户批准使用 SFS Turbo 作为共享的 `EVIDENCEROUTE_DB`）。
  - 工具调用超时：经用户同意后，调低托管 MCP 环境变量里的 `EVIDENCEROUTE_MAX_AGENT_CALLS`，然后重试。

### 3.5 验收第 3、4 条中属于 MVP 的部分
- [x] 同一个工作区开两条对话，同时发科研问题：两边的案例数据互不串扰，调用树和图谱各自独立。
- [x] 关闭网页再打开：回放完整。
- [x] 在终端停止 Harness 后重新启动：已完成的运行仍在。
- [ ] 之前没拉完的案例自动补拉：离线通过，真实环境未验证。
- [ ] 会话过期接续：请用户临时把控制台的空闲超时调短（比如 2 分钟），等过期后再发消息。确认 Harness 自动开了新会话并带上历史，调用树里出现「会话接续」节点。记录旧 session 的实际报错内容，据此校准 `SESSION_EXPIRED_PATTERNS`。测完后把空闲超时调回去。
- [ ] 平台日志标识比对：按用户决定跳过，不再查询。
- [ ] 记录账号的并发上限，以及有没有触发限流（对应 MAS 联调清单 F 节）。

### 3.6 收尾
- [x] 再执行一次 `scripts/mas_manifest.py`，和联调前的快照比对，原 MAS 仓库哈希完全一致。
- [ ] 联调中修过的代码：测试全部重跑通过，然后按主题提交。提交说明先给用户确认，结尾加上 `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`；不要 push，除非用户明确要求。
- [x] 更新 `docs/cloud_runbook.md`，列明实测结论和未验证项。
- [ ] 向用户汇报：哪些验收条目已通过，哪些未通过以及原因，还有哪些属于扩展项（E0～E6）、需要后续再做。

---

## 什么时候必须停下来问用户

- 需要修改 MAS 原仓库才能继续。
- 需要新开付费资源，或需要调用本文和 runbook 都没提到的 AgentArts 接口。
- 从外部访问不到托管 MCP，或者平台多实例导致案例数据一直不可达。这两种情况会影响 MVP 的整体方案。
- 实测接口和官方文档的差异大到需要改变架构（不只是改字段名）。
- 任何会产生费用、对外发布内容或修改云端配置的动作。

其他问题（字段名修正、界面细节、默认值、超时参数）由你自行决定，记进 `docs/decisions_log.md` 后继续往下做。

---

## 联调记录（逐项填写）

| 项目 | 实测结果 | 与文档是否一致 | 处理 |
|---|---|---|---|
| 3.2 辅助排障：11/28 Playground（不是 Harness 两轮验收） | 已切换 DeepSeek；用户确认两处出网配置均为公网。同一会话 13:59:35 首次报错、13:59:43 再次报错、13:59:52 第二次重试后失败 `[181001]`。最终异常链为 HTTP/1.1 读取响应头时 `httpcore.ReadError` → `httpx.ReadError` → `APIConnectionError`，无可据以判定原因的上游 HTTP 状态。 | 不适用 | 未验证密钥或断连方；保留现配置，待运行环境侧排查。 |
| 3.2 新环境 Playground | 11/28 用户确认切换新环境后 Agent01 能在 Playground 正常回答。 | 控制台单轮结果，不代表 Harness 两轮通过 | 旧环境读取响应头失败的根因未定；保持新环境配置，待确认后执行两轮 smoke。 |
| 3.2 新环境两轮 smoke | 同一 session，两轮各 9 帧，均有 id/event/data；event_type 均在顶层且一致。每轮均观察到 usage_summary；未观察到 processing_status 或 keepalive，另有一帧名称未单列。 | 两轮 smoke 通过 | 仅发两次；用户已在 Harness 页面确认最终正文、deepseek-flash 节点和耗时；截图根运行 5.91 s（不是模型耗时）。3.2 普通对话通过。 |
| 3.3 本地构建准备 | 已在独立目录准备 Dockerfile 及 17 个 MAS 运行文件；逐文件哈希与源文件相同，未复制凭据或运行数据。 | 按 Runbook | 2026-11-29：Docker Desktop 已本地构建 `evidenceroute-mas:arm64-local`，确认镜像为 `linux/arm64`；隔离容器内 `/mcp` 初始化、列出 5 个工具及不存在的案例返回 `found:false` 均通过。用户在本机已将镜像推送至西南-贵阳一 SWR 的 `llz-evidence/evidenceroute-mas:20261129-arm64`；推送返回的摘要 `sha256:3cedf450f7b1c4b089587ab6806181838d29429296fda88bdfeeed490ebb4d78` 与已验证的本地镜像一致。尚未部署或验证托管端点。 |
| Skill 前置条件（11/29） | 已核对既有两轮 smoke 和 SWR 摘要；本轮 7 项基线均通过（pytest 32、Vitest 72）；原 MAS 快照文件摘要与创建时一致，沿用供收尾比对。 | 一致 | 保留现有双 final 修复，按独立主题处理，不混入阶段 B；阶段 A 尚未创建运行时。 |
| er_mcp 批次 1：共享 AgentArts 客户端（11/29） | Ruff 格式与 lint、mypy（31 个源文件）、pytest（32 项）、离线 Fake E2E、前端格式检查、Vitest（72 项）及生产构建均通过；原 MAS 哈希与联调前基线一致。 | 符合设计 §4、§5 的 Harness 回归要求 | 仅本机 mock；未发真实请求。批次 1 已提交为 `7fb7ce9`；此项不代表 §6.0 全部通过。 |
| er_mcp 批次 2：领域一致性（11/29） | 原仓库与新版在 demo 和四个场景的决策、停止原因、动作序列、论断及证据 ID 集合完全一致；两项观察者测试通过。pytest 共 39 项；Ruff 格式和 lint、mypy 均通过；原 MAS 哈希与联调前一致。 | 符合设计 §3.2、§5.2，与 §5.3 的领域回调要求一致 | 仅本地 mock；实际事件入库和 §6.0 全量验收留待后续批次。 |
| er_mcp 批次 3：本地服务与适配器（11/29） | pytest 49 项、Ruff、mypy 通过；模拟 SSE 覆盖签名、成功、错误、追问、截断、缺字段及超时；本机 MCP 工具、SQLite 事件/租约、案例等待和超时降级测试通过。Mock CLI 案例完成，原 MAS 哈希与联调前一致。 | 本地测试通过；未验证真实 IAM 入口 | 第 6.1 步前不发真实请求；镜像和部署文档留给批次 4。 |
| er_mcp 批次 4：本地 ARM64 镜像（11/29） | `er-mcp:arm64-local` 已构建并确认为 `linux/arm64`，镜像清单摘要 `sha256:0e7b520b12bce6de13a4f72916298ffd6e34dca42afd9ca8e8974538fc4f2f4f`。禁用外网的 mock 容器通过 `/health`、MCP `initialize`、八个工具清单、未知案例 `found:false` 和 mock 案例结果拉取。pytest 49 项、Ruff、mypy 通过；MAS 哈希与联调前一致。 | 符合本地镜像验证标准 | 未推送、未部署、未发真实请求；批次提交后再完成 §6.0 全量验收。 |
| er_mcp §6.0：全量本地验收（11/29） | 批次 4 提交 `3858f19` 后复验：pytest 49 项通过（含五组 MAS 领域一致性及事件测试），Ruff lint/格式、mypy 通过；Fake E2E 通过（四个模拟案例、并发、隐藏/并行工具、权限、会话轮转、追问恢复、回放和重启恢复）；前端 Prettier、Vitest 72 项和生产构建通过。原 MAS 哈希与联调前基线一致。 | §6.0 通过 | 仅本机 mock；§6.1 首次真实请求须另行批准，Agent02 检索来源仍待实测。 |
| er_mcp §6.0：§6.1 前三处修复后复验（11/29） | pytest 53 项（含五组 MAS 一致性、独立会话、隐藏异常原文及轮询节流测试），Ruff lint/格式、mypy、Fake E2E、Prettier、Vitest 72 项及生产构建均通过；原 MAS 哈希与联调前基线一致。 | 通过 | 未发真实请求。 |
| er_mcp §6.1：真实调用前检查 | 用户确认 Agent02 未关联知识库，本轮只验调用链路，检索来源不计通过。离线检查发现本机未配置 ER_USER_ID 及 AGENT02_CHAT_URL～AGENT07_CHAT_URL。 | 配置未齐，未发送真实请求 | 等用户补齐本机配置后，从 Agent02 开始，首个失败即停。 |
| er_mcp §6.1：Agent02 首次真实 IAM 调用（11/29） | `SEARCH_SUPPORT`：HTTP 200，42.219 秒；未取得可识别的正文 `chat.final`（`final_mode` 未记录），未观察到 `chat.tool_call`，未通过 JSON 字段验证。此次只保留脱敏结构摘要，未区分 final 缺失或格式不符。 | 未通过，已按首个失败即停 | Agent03～07 未发送；未重试。Agent02 无绑定知识库，检索来源不计通过。先核对 Agent02 运行日志或另行批准一次仅采集帧结构的诊断。 |
| er_mcp §6.1：Agent02 单次形状诊断 | 经批准只发 1 次 `SEARCH_SUPPORT`：HTTP 200，8.375 秒，13 帧均有 `event:` 行。第 11 帧是正文 `chat.final`，`content` 为空字符串、`final_mode=patch_segment`、缺少 `is_complete`；第 13 帧是 `is_complete:true` 且不带正文和 `final_mode` 的结束标记。无追问、暂停、错误、interrupt、超时或传输异常。会话标识 13/13 匹配；12/13 帧的 request_id 与响应头一致，例外为 `context.usage`。 | 与当前生产解析及 fixture 对正文 final 必须有 `is_complete:true` 的假定不一致；不是无 final、仅结束标记或传输截断。 | 完整脱敏形状见 `.local/live/agent02-diagnostic-shapes.json`。未核验 JSON 正文；未改 Agent02、未调用 Agent03～07。停在形状结论，后续按单一格式同步生产、官方 fixture 和 Fake。 |
| §6.4：平台是否接受客户端指定的 Mcp-Session-Id | 待实测 | | |
| §6.4：启动后不轮询 5 分钟，后台是否继续执行 | 待实测 | | |
| MCP 运行时 API Key 认证的请求头 | | | |
| Authorization 是否透传到容器 / 是否返回 Mcp-Session-Id | | | |
| Skill 导入结果 / 校验报错 | | | |
| 沙箱 python3 版本、Skill 脚本路径 | | | |
| bash 工具调用的 tool_call / tool_result 形状 | | | |
| 沙箱到 MCP 的连通性（found:false） | | | |
| 真实案例总耗时、bash 是否超时、输出是否截断 | | | |
| Harness 能否拉到 Skill 创建的案例（多实例） | | | |
| SSE 帧结构 | 3.2 第 1 轮：HTTP 200，`text/event-stream`；2 帧均有 `id:`、`event:` 和 `data:`，JSON 顶层有 `event_type`，未观察到外层 `data` 对象。 | 已观察到的帧一致 | 第 1 轮业务错误后停止；摘要见 `.local/live/smoke-agent01-shapes.json`。 |
| delta / final 字段与 final_mode | 11/28 新环境两轮均各有两个 delta（累计 115、119 字），各有两个 final：先是空正文的 `patch_segment`，再是无 content/final_mode 的结束帧。 | 存在额外结束帧 | 生产、fixture、Fake 同步校正；不使用字段回退。 |
| usage_metadata 嵌套 | 两轮各 1 次，`metadata.usage_metadata.model_name=deepseek-flash`，`metadata.total_latency_ms` 分别为 1256.88、889.63。 | 一致 | 模型名和耗时已实测。 |
| chat.error 字段 | `chat.error` 的 JSON 顶层为 `error`（字符串）、`event_type`、`request_id`、`session_id`；会话标识匹配发出请求。 | 一致 | 经批准单次重发（2026-11-27 21:31，北京时间）仍收到 `chat.error`，无 `chat.final`；错误正文含模型相关字样和 `401`，这是错误正文里的状态，非已验证的网关 HTTP 状态。已用 LTS 导出按同一会话和 request_id 核对：Agent01 上游模型的 OpenAI 兼容流式调用失败，框架错误 `[181001]`，上游返回 `401 Invalid authorization header`。入口 IAM 与上游模型认证是两段；日志未确定是密钥、格式还是配置映射问题。3.2 未通过，等用户先只读核对模型配置。 |
| tool_call / tool_result 是否覆盖 MCP，工具名格式 | | | |
| tool_result 截断与 case_id 位置 | | | |
| ask_user_question / resume 结构 | | | |
| Harness 能否从外部访问托管 MCP | | | |
| 多实例下案例数据是否可见 | | | |
| 工具调用超时上限 | | | |
| 会话过期的实际报错 | | | |
| 控制台日志中的关联标识 | | | |
| 并发上限 / 限流 | | | |
### §6.1 回答帧对比（Agent02 沿用上一轮，其他各调用一次）

共六次新增请求，顺序 Agent03→04→05→06→07→01，无重试；七份形状记录只含结构，位于 `.local/live/agent01-diagnostic-shapes.json` 至 `agent07-diagnostic-shapes.json`。各样本均 HTTP 200、SSE 正常结束。正文帧均为 `chat.final`、`content` 为空字符串、`final_mode=patch_segment`、无 `is_complete`；独立结束标记均为 `chat.final`、`is_complete:true`、无 `content/final_mode`。两帧之间均有 `chat.usage_summary`。表中帧号包含探针记录的非数据块。

| Agent / 动作 | 耗时 / 帧数 | 正文帧 | 结束标记 | 工具等事件（正文帧前） | 回答 JSON 与必需字段 |
|---|---|---|---|---|---|
| 01 / 普通对话 | 42.047 秒 / 8 | #6 | #8 | 无 | 普通文本，不要求 JSON |
| 02 / `SEARCH_SUPPORT` | 8.375 秒 / 13 | #11 | #13 | 无 | 上一轮仅采形状，未检查 `evidence` |
| 03 / `RUN_METHOD_AUDIT` | 58.328 秒 / 26 | #24 | #26 | 无 | JSON 对象；`findings`、`overall_risk` 齐全，类型符合 |
| 04 / `DECOMPOSE_CLAIMS` | 48.672 秒 / 15 | #13 | #15 | 无 | JSON 对象；`claims` 齐全，类型符合 |
| 05 / `AUDIT_DATASET` | 48.672 秒 / 20 | #18 | #20 | `chat.tool_call`、`chat.tool_update`、`chat.tool_result` 各 1 帧 | JSON 对象；`findings`、`condition_gaps` 齐全；`findings` 实际为对象，合同要求数组 |
| 06 / `RESOLVE_CONFLICT` | 45.594 秒 / 20 | #18 | #20 | `chat.tool_call`、`chat.tool_update`、`chat.tool_result` 各 1 帧 | JSON 对象；`conflicts` 齐全，类型符合 |
| 07 / `FINAL_SYNTHESIS` | 46.734 秒 / 13 | #11 | #13 | 无 | JSON 对象；`decision`、`summary`、`recommendations`、`limitations`、`unresolved_questions`、`evidence_ids_used` 齐全，类型符合 |

未观察到追问、暂停、中断或 `chat.error`。所有事件数据帧均有 `event:` 行且 `session_id` 与请求一致；带 `request_id` 的数据帧中，仅 `context.usage` 与响应请求 ID 不同。Agent03 的 #14 是无 `event:`、无 `data:` 的块，不计为业务事件。Agent03～07 的 JSON 均从拼接后的 `chat.delta` 取得；这里只诊断 JSON 形状，不代表生产 §6.1 已通过。所有实测仅覆盖 `patch_segment`，未观察到 `append` 或 `replace_turn`。Agent05 的动作输出类型差异与双帧组装是两个问题，均不擅自放宽。采集结束时未修改代码或平台配置；后续本地改动和复验见下。
**统一组装与动作指令修订：本地 §6.0 预验收**。Python 67 项通过（含七份实测形状在 Harness 和 er_mcp 的双端回放、异常尾帧、Agent05 对象不被接受及五组原 MAS 领域一致性）；Ruff、mypy、Fake E2E、Prettier、Vitest 72 项和生产构建通过。原 MAS 清单哈希与联调前一致。两项改动待分别批准提交；尚未发出重新验收 §6.1 的真实请求。

### §6.1 严格复测（2026-11-29）

提交 `71d497e`、`edb2779` 后 §6.0 复验通过：Python 67 项、前端 72 项、Ruff、mypy、Fake E2E、Prettier 和生产构建通过；原 MAS 哈希与联调前一致。经批准执行 §6.1，使用生产解析器，不重试。脱敏摘要见 `.local/live/er-mcp-6-1-strict-20261129.jsonl`，不含正文或凭据。

| Agent / 动作 | HTTP / 耗时 | final_mode | 工具调用 / 结果 | 严格复测结果 |
|---|---|---|---|---|
| 02 / `SEARCH_SUPPORT` | 200 / 10.000 秒 | `patch_segment` | 0 / 0 | 链路通过；`evidence` 是空数组。无可核验条目，且 Agent02 未关联知识库；无法核验 `source_id`、原文引文或页码，知识库来源未通过核验，也无依据判断来源编造。 |
| 03 / `RUN_METHOD_AUDIT` | 200 / 13.625 秒 | `patch_segment` | 1 / 1 | 通过；`findings` 为数组，`overall_risk` 为字符串。 |
| 04 / `DECOMPOSE_CLAIMS` | 200 / 10.734 秒 | `patch_segment` | 0 / 0 | 组装完成，但无法从回答解析出完整 JSON 对象，未进入 `claims` 校验。按首个失败即停。 |
| 05～07 | — | — | — | 未发送请求；Agent05 的新动作指令尚未线上验证。 |

§6.1 未通过，未进入 §6.2。未保留 Agent04 正文，不能仅凭此结果判断是模型输出还是组装后的内容出了问题；未修改生产解析或 Agent 配置。

### §6.1 Agent04 单次诊断（2026-11-29）

经批准仅向 Agent04 发送一次与严格复测相同的 `DECOMPOSE_CLAIMS` 任务，不重试。HTTP 200，17.110 秒，正文为 `patch_segment`；`chat.delta` 拼接与生产 `TurnAssembler` 输出均为 3666 字符，且逐字符相同。两者的整段 JSON 检查均因开头是代码围栏而在第 1 行第 1 列报错；现有解析器能从中提取合法 JSON 对象。`claims` 是数组，10 项均为对象，`claim_id`、`text`、`claim_type`、`importance`、`conditions` 均齐且类型符合。本次严格解析通过，上一轮失败未复现；不能据此确定上一轮根因。脱敏摘要与帧结构见 `.local/live/agent04-strict-diagnostic-20261129.json`，无正文、无凭据。未修改生产代码或 Agent 配置，未调用 Agent05～07，§6.1 整体仍待完成。

### §6.1 继续验证 Agent05～07（2026-11-29）

经批准从 Agent05 继续，逐个各发一次，不重试。脱敏摘要见 `.local/live/er-mcp-6-1-strict-05-07-20261129.jsonl`。

| Agent / 动作 | HTTP / 耗时 | final_mode | 工具调用 / 结果 | 严格复测结果 |
|---|---|---|---|---|
| 05 / `AUDIT_DATASET` | 200 / 8.016 秒 | `patch_segment` | 0 / 0 | 新指令通过；`findings` 是数组，7 项均具备 `dimension`、`status`、`severity`、`finding` 字符串字段；`condition_gaps` 是数组，8 项均为字符串。 |
| 06 / `RESOLVE_CONFLICT` | 200 / 6.890 秒 | `patch_segment` | 0 / 0 | 通过；`conflicts` 是数组。 |
| 07 / `FINAL_SYNTHESIS` | 200 / 10.125 秒 | `patch_segment` | 1 / 1 | 通过；`decision`、`summary` 是字符串，`recommendations`、`limitations`、`unresolved_questions`、`evidence_ids_used` 均为数组。 |

§6.1 调用链路通过：Agent02～07 均已各有一次通过严格解析的实测。Agent04 曾单次失败，随后通过，原失败原因未确定；Agent02 的 `evidence` 为空数组，知识库原文来源未验证。未进入 §6.2，未修改生产代码或 Agent 配置。

### §6.1 Agent04 格式重试改动后的五次实测（2026-11-29）

§6.0 全量复验先通过：Python 74 项（含原 MAS 一致性、同会话格式重试、无剩余额度、事件留证及 20 KiB 脱敏上限）、Ruff、mypy、Fake E2E、Prettier、Vitest 72 项和生产构建；原 MAS 文件清单哈希与联调前一致。

经批准对 Agent04 连续执行五次 `DECOMPOSE_CLAIMS`，每次是独立案例/会话。脱敏诊断见 `.local/live/agent04-format-retry-20261129.jsonl`。五次均 HTTP 200、首次即通过，实际共五条请求，无失败样本、未触发线上格式重试；同会话补发和预算扣减由离线测试验证。

| 次数 | 耗时 | `claims` 项数 | 首次通过 | 格式重试 | 失败分类 |
|---:|---:|---:|---|---|---|
| 1 | 47.829 秒 | 11 | 是 | 否 | 无 |
| 2 | 8.733 秒 | 9 | 是 | 否 | 无 |
| 3 | 16.797 秒 | 8 | 是 | 否 | 无 |
| 4 | 18.172 秒 | 10 | 是 | 否 | 无 |
| 5 | 16.108 秒 | 10 | 是 | 否 | 无 |

原始偶发失败根因仍未确定。未修改云端 Agent 配置，未放宽 `EXPECTED_FIELDS`；尚未重新从 Agent02 跑 §6.1，也未进入 §6.2。

### §6.1 提交 d894f6f 后复验

经批准依次验证 Agent02～07。六个动作均通过生产解析，最终响应均为 HTTP 200、`patch_segment`；共发出七条请求。脱敏记录保存在 `.local/live/er-mcp-6-1-d894f6f-20261129.jsonl`。

| Agent / 动作 | 总耗时 | 调用次数 | 结果 |
|---|---:|---:|---|
| 02 / `SEARCH_SUPPORT` | 41.016 秒 | 1 | 首次通过；`evidence` 是空数组。未关联知识库，无原文可核验，知识库来源未验证。 |
| 03 / `RUN_METHOD_AUDIT` | 41.375 秒 | 1 | 首次通过；`findings` 为数组，`overall_risk` 为字符串。 |
| 04 / `DECOMPOSE_CLAIMS` | 47.967 秒 | 1 | 首次通过；`claims` 为数组。 |
| 05 / `AUDIT_DATASET` | 42.547 秒 | 1 | 首次通过；7 项 `findings` 和 22 项 `condition_gaps` 的结构均符合要求。 |
| 06 / `RESOLVE_CONFLICT` | 39.265 秒 | 1 | 首次通过；`conflicts` 为数组。 |
| 07 / `FINAL_SYNTHESIS` | 49.125 秒 | 2 | 首次无法解析出 JSON 对象；生产适配器同会话补发一次，补发后六个必需字段齐全且类型正确。共观察到 1 次工具调用及其结果。 |

§6.1 调用链路复验通过，线上格式重试实际触发并成功一次。未进入 §6.2；未改生产代码或云端配置。

### §6.2 本机完整案例

经批准在 `managed_iam` 模式下运行一个 `paper_applicability` 案例 `ER-2677989F85`，用 `.local/live/er-mcp-6-2-d894f6f.sqlite` 隔离数据；脱敏摘要见 `.local/live/er-mcp-6-2-d894f6f-summary.json`。

| 步骤 | 动作 | 实际调用 | 耗时 |
|---:|---|---|---:|
| 1 | `DECOMPOSE_CLAIMS` | Agent04 | 12.186 秒 |
| 2 | `SEARCH_SUPPORT` | Agent02 | 57.703 秒 |
| 3 | `VERIFY_EVIDENCE` | Agent04 | 35.984 秒 |
| 4 | `SEARCH_COUNTER` | Agent02 | 45.827 秒 |
| 5 | `RESOLVE_CONFLICT` | Agent06 | 33.530 秒 |
| 6 | `RUN_METHOD_AUDIT` | Agent03 | 26.453 秒 |
| 7 | `FINAL_SYNTHESIS` | Agent07 | 26.000 秒 |

§6.2 通过：238.234 秒后达到 `completed`，停止原因为 `STOP_WITH_HUMAN_REVIEW`，不是预算耗尽或超时；报告结论为 `CONDITIONALLY_APPLICABLE`。七个步骤均真实调用预期 Agent、HTTP 200 且首次通过，调用预算为 7/10，无格式补发。24 条事件序号连续，开始、结束及状态快照均与执行轨迹一致。Agent05 未被该案例调度，已在 §6.1 单独验证。账本有 28 条证据记录，不代表已核验知识库原文来源。未启动 §6.3，未修改生产代码或云端配置。

### §6.3 前置：本地 Skill 和 Harness 接入（2026-11-30）

本地改造按批准提前，未部署、未打包上传、未发布。无凭据 Skill CLI、Bearer 与 `Mcp-Session-Id` 转发、配对 bash 结果首行识别、排队超时，以及模拟 Agent01 执行真实 Skill 子进程的链路已完成。

§6.0 离线复验通过：Python 78 项（含 MAS 一致性、Skill CLI JSON/SSE、会话复用和无凭据错误、Bearer、排队超时），Ruff、mypy、模拟端到端测试（新版 er_mcp + mock 子 Agent）、Prettier、前端 73 项及生产构建通过。原 MAS 哈希与联调前一致。真实 §6.3 尚未启动；待本地提交说明确认后，由用户在自己的终端运行服务。真实 Agent01 Skill 仍在 §6.5 验证。

### §6.3 本机 Skill → er_mcp → 真实子 Agent（2026-11-30）

| 检查项 | 实测结果 | 判定 |
|---|---|---|
| Harness 发起一轮，模拟 Agent01 执行真实 Skill CLI | 隔离运行 `run_01M8N3K8D8BYA5YP1SBCQC5J0R`，案例 `ER-84B8EB7250`，Harness 157.798 秒完成，无流错误；未调用真实 Agent01。 | 通过 |
| Skill 首行与会话 | bash stdout 首行 JSON 含匹配的 `case_id`、`status: running` 和 `mcp_session_id: null`。本机 MCP 不分配会话 ID；本轮未实测非空 ID 转发，平台会话行为留待 §6.4。 | 本机首行通过；云端会话未验证 |
| MCP 完整结果 | `get_case_result` 返回 `found:true`、`completed` 和完整报告；`mock_mode:false`，实际执行 Agent04 拆解、Agent02 检索两次、Agent07 综合（4/10 次调用）。停止原因 `ABSTAIN_INSUFFICIENT_EVIDENCE`，结论 `INSUFFICIENT_EVIDENCE`，证据 0 条；不是网络失败、预算耗尽或超时。 | 通过 |
| Harness 识别与拉取 | `case.detected` 使用 `tool_result`，随后 `case.fetched`；案例 ID 一致，案例节点作为实际观测挂在 bash 节点下，四个步骤挂在案例节点下。证据图接口返回 1 个回答、12 个论断、0 条边，与无证据相符。 | 通过：已用用户截图核对调用图渲染，案例下依次显示拆解论断、两次检索支持证据、合成判断 |
| 原 MAS 文件哈希 | 与本轮开始前 `.local/mas-post-skill-local.json` 一致。 | 通过 |

§6.3 通过。未部署、未推送、未发布。§6.4 的云端签名凭据方案及各云端操作仍须先经用户确认。

### §6.4 前置：运行时委托与新版镜像（2026-11-30）

| 检查项 | 实测结果 | 判定 |
|---|---|---|
| 出站取证 | `agency` 显式选择元数据取证，按每次签名刷新，无长期密钥回退；使用模拟元数据做离线验证，未请求真实元数据或子 Agent。 | 本地通过，云端授权与取证待测 |
| 离线回归 | 85 项 Python 测试、Ruff 格式与 lint、类型检查（37 个文件）、模拟端到端通过。 | 通过 |
| 本地 ARM64 构建 | Docker 引擎可用；构建在查询 `python:3.11-slim` 的 Docker Hub 匿名拉取令牌时连接超时，尚未进入应用构建。 | 未通过，未进行本版容器冒烟、推送或部署 |
| 本地 ARM64 构建复验 | 用户拉取 `python:3.11-slim` 后构建成功；`er-mcp:agency-arm64-local` 实测 `linux/arm64`，本地镜像清单摘要 `sha256:2bb742ce7ee9c2f0e881d8e212edd19fee159a2e825fc32c0451f0f54960786d`。 | 通过，未推送 |
| 新版容器冒烟 | 禁用外网、未加载凭据；健康检查、MCP 初始化、8 个工具、未知案例返回 `found:false`、模拟案例完成且可取回完整结果。 | 本地通过；真实委托与托管端点仍待验证 |
| SWR 推送 | 用户登录后，将 `llz-evidence/er-mcp:20261130-agency-arm64` 推送到西南-贵阳一。SWR 返回的清单摘要 `sha256:2bb742ce7ee9c2f0e881d8e212edd19fee159a2e825fc32c0451f0f54960786d` 与通过冒烟的本地镜像一致。 | 通过；未创建运行时、未变更 IAM 权限 |
| 创建托管 MCP 运行时 | 用户在西南-贵阳一创建 `runtime-zsiywzxi`，反馈控制台状态为「正常」。 | 创建完成（用户确认）；尚未从本机验证端点、入站认证或出站委托，未启动云端案例 |
| 托管端点只读验收（本地预检） | 当前仓库 `.env` 未读到非空的 `MAS_MCP_URL`、`MAS_MCP_API_KEY`；在发送请求前停止，未输出凭据。 | 待补齐配置，尚未验证网关 |
| 托管 MCP 只读连通性 | 使用控制台提供的精确访问地址（保留 `/invocations?endpoint=Latest`）。无凭据初始化返回 401；Bearer 初始化识别为 EvidenceRoute MCP，列出预期 8 个工具，未知案例 `get_case_status` 返回 `found:false` 且 ID 匹配。 | 通过；本次未收到 `Mcp-Session-Id`，请求头是否透传不可判定。未启动案例、未验证出站 IAM 或会话亲和性。 |
| §6.4 单案例：客户端指定 MCP 会话，静默 5 分钟 | `ER-70FC2C940B`：初始化 HTTP 200，通知 202，唯一一次 `start_case` HTTP 200（0.610 秒）返回 `queued`；静默 300.0 秒后，用相同 `Mcp-Session-Id` 查同一案例，HTTP 200、`found:false`。四次响应均未返回会话头。 | 案例可查回这一项未通过；未取得事件、结果或子 Agent 调用证据，后台是否继续、委托是否有效及是否命中同一实例均未知。未重发启动请求。 |
| §6.4 导出日志复核（12-01） | 7337 行 CSV 中按完整案例步骤会话 ID 关联，11-30 北京时间首次出现 23:05:19 Agent04/1、23:06:14 Agent02/2、23:06:28 Agent02/3、23:07:20 Agent07/4；四步都有模型调用开始记录，均在静默期。另有 23:20:44 的 5 条 MCP 启动及 `/ping` 404 日志，无本次两请求的实例配对。 | 已证明无轮询期间后台推进且实际触达子 Agent；案例终态、结果是否写入、启动/查询是否同实例仍未知。仅离线分析，未重跑。 |

### §6.4 会话路由与健康检查修订（2026-12-01）

| 检查项 | 实测结果 | 判定 |
|---|---|---|
| §6.0 离线复验 | Python 86 项、前端 73 项；Ruff、mypy（37 个源文件）、Prettier、生产构建、模拟端到端及原 MAS 哈希比对通过。测试覆盖 GET `/ping` 忙闲、实例信息、Skill 与 Harness 请求头。 | 通过；仅本地，不代表平台路由已验证 |
| 新版 ARM64 镜像 | 构建命令未能连接 Docker Desktop Linux 引擎（本机命名管道不存在）。 | 待 Docker 启动后重新构建及断网容器冒烟；未推送、未部署或发云端请求 |
| 新版 ARM64 镜像复验 | Docker Desktop 启动后，本地 `er-mcp:session-arm64-local` 构建成功，架构 `linux/arm64`，镜像清单摘要 `sha256:a3b283bca81df582cdf30df949054ba4d85fee2672ee08a78a4ed67c1d4a7861`。断网容器通过 `/health`、`GET /ping`（Healthy）、MCP 初始化、9 个工具、`get_server_info` 返回稳定实例、未知案例 `found:false`、模拟案例和完整结果取回。 | 本地通过；未推送、未更新运行时或发云端请求 |
| 会话修订镜像推送 | 西南-贵阳一 SWR `llz-evidence/er-mcp:20261201-session-arm64` 推送成功，远端清单摘要 `sha256:a3b283bca81df582cdf30df949054ba4d85fee2672ee08a78a4ed67c1d4a7861` 与本地受测镜像一致。 | 通过；未更新运行时，未发送诊断请求 |
| 运行时更新 | 用户在控制台确认完成现有 `runtime-zsiywzxi` 镜像更新。 | 用户确认；以下五次请求均可调用新版 `get_server_info`。 |

#### 会话路由对照实测（北京时间 2026-12-01）

| 请求 | HTTP | 实例 ID | 进程启动时间（UTC+08:00） | 运行中案例数 | 响应含 `Mcp-Session-Id` |
|---|---:|---|---|---:|---|
| S1-1 | 200 | `451aa8f7a57a4e6a865d913e7ec89314` | `2026-12-01T11:57:52.145+08:00` | 0 | 无 |
| S1-2 | 200 | `451aa8f7a57a4e6a865d913e7ec89314` | `2026-12-01T11:57:52.145+08:00` | 0 | 无 |
| S2 | 200 | `8bc971f6c69e4796b8e6db8d5e149ef0` | `2026-12-01T11:59:00.096+08:00` | 0 | 无 |
| no-header-1 | 200 | `52cd401af98e45b18d5563c8fc831cba` | `2026-12-01T11:59:01.086+08:00` | 0 | 无 |
| no-header-2 | 200 | `1c923ab3ed6549a2b29af77ab11f1ca6` | `2026-12-01T11:59:01.186+08:00` | 0 | 无 |

路由对照通过：携带相同 `X-Hw-Agentarts-Session-Id` 的 S1 两次命中同一实例；不同会话 S2 命中另一实例；本次不带此头的两次请求各命中不同实例。该结果不是旧案例两次请求的直接实例证据。只读诊断未启动案例、未调用模型；真实案例静默 300 秒后的查回和平台 `/ping` 的 `HealthyBusy` 尚待验证。

#### 同会话静默 5 分钟真实案例（北京时间 2026-12-01）

| 检查项 | 实测结果 | 判定 |
|---|---|---|
| 启动与静默 | 案例 `ER-DC8A838F04`：初始化 HTTP 200、通知 HTTP 202、仅一次 `start_case`（HTTP 200，0.531 秒）返回 `queued`；2026-12-01T12:03:03.164+08:00 至 2026-12-01T12:08:03.166+08:00 期间 300.0 秒未发业务请求。 | 通过 |
| 同会话查询与后台执行 | 用相同 `X-Hw-Agentarts-Session-Id` 查询，HTTP 200、`found:true`、`completed`；拉回 15 条事件。静默窗口内四步均成功：Agent04 `DECOMPOSE_CLAIMS` → Agent02 `SEARCH_SUPPORT` → Agent02 `SEARCH_SUPPORT` → Agent07 `FINAL_SYNTHESIS`；`case.finished` 时间为 2026-12-01T12:05:22.241+08:00，距 `case.started` 138.330 秒。 | 通过；无轮询仍执行并完成 |
| 结果与网关 | 完整结果案例 ID 匹配，`mock_mode:false`，4 次子 Agent 调用，终止原因为 `ABSTAIN_INSUFFICIENT_EVIDENCE`（业务上证据不足，不是运行失败）；发送 `start_case` 至完成查回共 303.703 秒（含静默）。本轮请求均返回 200 或 202，未见网关超时，未返回 `Mcp-Session-Id`。 | 通过 |
| 云端 `GET /ping` | 未取得本轮平台探测 `HealthyBusy` 的响应证据；静默期间未主动发探测请求，也未用其他工具结果代替。 | 未观测；本地 Busy 测试不作云端通过依据 |
| 原 MAS 仓库一致性 | 使用 `scripts/mas_manifest.py` 重新生成哈希快照，与联调前快照完全一致。 | 通过 |

真实案例查回与后台执行验证通过；云端 `HealthyBusy` 单项未观测。停在 §6.4，未开始 §6.5。

| 补查项 | 结果 | 判定 |
|---|---|---|
| 云端 `/ping` 日志补查 | 目标为 `runtime-zsiywzxi` 的 LTS 日志，时间范围为北京时间 2026-12-01 12:03～12:08。本机没有该时段的导出文件；当前无法访问控制台，未取得平台探测的状态码及响应正文。未向运行时发新请求。 | 未观测（未取得日志，不等于已检索无记录）；不阻塞 §6.5。 |

#### 待决事项：Agent02 知识库与证据可追溯性（联调后决定）

Agent02 尚未挂知识库。真实案例可能没有证据条目，或只有模型提供、未能追溯到原文的线索；Agent04 在缺少可追溯原文时也无法核验。演示时预期多为「证据不足」或「需要人工复核」，不把链路通过当作证据已经核验。可选方向：如实演示；给 Agent02 增加学术搜索 Skill；或在本地补查论文（原 E1/E2 精简版）。由用户在联调完成后决定，本阶段不实施。

#### §6.5 阶段 C 本地打包（2026-12-01）

| 检查项 | 实测结果 | 判定 |
|---|---|---|
| §4.4 本地 Skill 包 | 经用户同意生成 `.local/skill/evidenceroute.zip`，3 个文件、5056 字节。ZIP 完整性、目录结构、大小及端点配置与本机配置的一致性均通过校验；只封装 MCP 地址及入站 API Key，不含 AK/SK、`.env`、缓存。临时配置已清理，不输出凭据。打包离线测试 4 项通过。 | 阶段 C 通过；未导入、未修改或发布 Agent01。阶段 D 先核对 Agent01 委托的 OBS 权限，导入须再次批准。 |

#### §6.5 阶段 D 导入前核对

| 检查项 | 结果 | 判定 |
|---|---|---|
| OBS 服务授权 | 用户确认 AgentArts「授权管理 → 云服务」中 OBS 已授权。Agent01 显示绑定 `DefaultAgentArtsRuntimeAgency`；未确认当前操作账号的细粒度 IAM 策略，不据此修改运行时委托。 | 平台 OBS 授权已确认；带凭据 Skill 导入待用户单独批准。 |
| Skill 导入授权 | 用户已同意将本机带 MCP 入站 API Key 的 ZIP 导入 AgentArts「我的资产 → Skill」；授权范围仅限导入，不含绑定、修改或发布 Agent01。 | 已获同意；等待用户在控制台操作及反馈，尚未验证导入成功。 |
| Skill 导入结果（2026-12-02） | 用户确认 `evidenceroute` 已导入 AgentArts「我的资产 → Skill」。 | 导入通过（用户确认）；待只读核对 Agent01 当前关联环境的出网方式，未绑定或发布。 |
| Agent01 出网核对（2026-12-02） | 用户确认 Agent01 当前关联环境显示「公网访问」。 | 出网配置核对通过（用户确认）；尚未从 Agent01 验证 MCP 连通性，等待配置修改及保存的单独批准。 |
| Agent01 配置修改授权（2026-12-02） | 用户确认可在控制台绑定 `evidenceroute`、仅启用内置 `bash`、更新提示词增补并将会话空闲超时设为 60 分钟，保持模型、认证和环境不变。 | 仅批准修改和保存；等待用户反馈保存结果，发布须另行批准。 |
| Agent01 配置保存（2026-12-02） | 用户确认已保存、未发布；本机 `AGENT01_IDLE_TIMEOUT_S` 已核对为 `3600` 秒（60 分钟）。 | 保存通过（用户确认）；线上版本是否生效尚未验证，待单独授权发布。 |
| Agent01 发布核对（2026-12-02） | 用户已授权发布，反馈「已修改，正常状态」；尚未明确该状态是否对应本次发布的新版本。 | 待核对发布记录；未启动阶段 E 测试。 |
| Agent01 发布结果（2026-12-02） | 用户确认本次配置已发布，控制台状态「正常」。 | 发布通过（用户确认）；阶段 E 环境探测待单独批准，尚未发送 Playground 消息。 |
| 阶段 E.1：首次 Playground 环境探测 | 用户反馈一次 bash 调用返回 `Python 3.12.10`；限定路径含 `evidenceroute` 的 `find` 无匹配输出，退出码 1，stderr 已重定向，具体错误未知。未运行脚本、未访问 MCP、未启动案例。 | Python 通过；脚本路径及工具调用参数未核实，E.1 未通过。先只读核对已发布配置和现有调用详情，不进入 E.2。 |
| 阶段 E.1：已发布配置复核 | 用户确认已发布 Agent01 绑定 `evidenceroute`，上一轮可见调用仅为 `bash`。未取得该轮 Skill 加载或脚本挂载的直接证据。 | 绑定确认；脚本定位仍待验证。不调整配置、不进入 E.2。 |
| 阶段 E.1：显式加载 Skill 复测 | 用户转述 Playground：`skill_tool(skill_name="evidenceroute")` 返回 `Skill not found: evidenceroute`，有限工作区搜索无脚本；尚未从原始工具轨迹核对。未执行脚本、访问 MCP 或启动案例。Managed Agents 文档要求对话使用 Skill 前核对 Agent01 所绑定委托的 OBS 细粒度权限；资产导入成功及 OBS 服务已授权不等于该委托有权下载。 | E.1 暂停；优先只读核对委托有效权限和现有轨迹。根因未确认，不改 IAM、不重导入或发布。 |
| 阶段 E.1：补充 OBS 授权 | 用户确认已按上一步为 `DefaultAgentArtsRuntimeAgency` 授权。 | 待在 Agent01 新会话复测 Skill 加载和脚本路径；授权效果尚未验证。 |
| 阶段 E.1：补充授权后复测（2026-12-03） | 用户反馈 Playground 已返回正文：`evidenceroute` 加载成功，bash 确认脚本存在且可读：`/home/service/.jiuwenswarm/service_default/agent_default/agent/jiuwenclaw_workspace/skills/evidenceroute/scripts/er_case.py`。此前实测 Python 3.12.10。本轮未执行脚本、访问 MCP 或启动案例。 | 环境和脚本定位通过；仅观测到本会话路径，不据此断定跨会话路径固定或旧故障的唯一原因。bash 原始参数字段和 timeout 尚未取得，待从现有调用详情核对。 |
| 阶段 E.1：bash 调用详情与 E.2 授权 | 用户提供的 Playground 调用详情中，参数含 `command` 和 `description`，未显示 `timeout`；工具返回 `success=True`、`EXISTS: yes`、`READABLE: yes`。本次仅检查文件，不能据此推断长调用的默认超时或官方 SSE 帧结构。 | E.1 探测通过；用户同意 E.2 在新会话只读查询不存在的案例，尚无查询结果。 |
| 阶段 E.2：Playground → Skill → 托管 MCP 只读连通性（2026-12-03） | 据用户转述的 Playground 结果，执行 `er_case.py status` 查询测试编号 `ER-0000000000`，专用运行时会话正确回显，未指定 MCP 会话；退出码 0、无 stderr，返回 `found:false` 且 `case_id` 匹配。未执行 `run`、未创建案例。本条依据 Playground 回报，未独立核对原始 bash 调用或网关日志。 | 只读连通性通过（用户回报）；真实案例、长调用及输出截断留待 E.3 单独批准。 |
| 阶段 E.3：Playground 真实案例（2026-12-03） | 据用户提供的 Agent01 最终答复，`ER-48F1CEDFC9` 使用 `paper_applicability`，状态 `completed`、`mock_mode:false`，报告 4 步成功，`decision=INSUFFICIENT_EVIDENCE`，`stop_reason=ABSTAIN_INSUFFICIENT_EVIDENCE`，需人工复核；证据数为 0，13 条声明均未评估。答复称仅启动一次；未独立对照原始工具轨迹。 | 真实案例取得终态并在答复中保留编号、区分证据不足与运行失败。总耗时、bash 的 timeout 与执行结果、工具结果首行完整性及是否截断待核对；未决问题在答复中有省略，不能认定已原样呈现全部字段。未进入 E.4。 |
| E.3 工具轨迹复核 | 所贴材料按参数/结果配对共 7 次 bash：1 次 `run`（显式场景，`timeout:900`）、1 次尝试读平台输出文件（FileNotFoundError）、1 次同案例同运行时会话 `result`（退出 0，输出 66341 字节）、4 次本地结果解析。仅 1 次启动，未见超时；4 次子 Agent 调用是另一个计数。实际总耗时未提供。 | 案例执行与同会话结果查回通过；终答未原样呈现全部未决问题，其称“其余 5 条”与已显示至少 C1～C7 的逐声明未决项不符。 |
| E.4 形状初核（Playground） | `run` 参数含 command、description、timeout；结果显示 65KB 输出包装在 `<persisted-output>`，仅展示前 2KB；预览内启动 JSON 首行完整且有终态摘要，但整个工具内容的第一行不是 JSON。后续 bash 无法读取该次包装所指文件，不推断通用存储机制。 | 与当前 Harness 首行解析假设存在风险；控制台展示并非官方 InvokeChat SSE 帧。待核实同轮原始工具调用与结果事件，不按展示文本加回退。 |
| E.4 官方 InvokeChat 大输出形状探测（2026-12-03） | 一次请求，HTTP 200，5.72 秒，1 次 bash 调用及 1 次按调用 ID 配对的结果。两帧均有 event 行。`tool_call.arguments` 是 JSON 字符串，解码后 command、description 均为字符串，与指定的无敏感测试命令一致。`result` 是 2214 字符的字符串：包装起始标签偏移 31、预览标签偏移 152、开头标记偏移 174、结尾标记未出现。未保存原文或会话 ID。 | 已确认官方事件中也有大输出预览包装，不能把 result 首行直接当作脚本摘要。本次未调用 Skill、MCP 或子 Agent，不是原案例的帧回放；未采集前缀字面格式。生产、fixture、模拟端的合同对齐尚待处理。 |
| E.4 本地参数合同对齐 | Harness、fixture、模拟 Agent01 已按官方实测同步工具参数，专项用例先失败后通过；完整 Python 离线测试 91 项通过。 | 参数侧通过；结果包装侧仍缺精确模板，未提交、未进入阶段 F。 |
| E.4 官方大输出包装模板复验 | 获批后仅一次 InvokeChat：HTTP 200、7.64 秒，单个 bash 调用与结果匹配。生成虚构启动回执及填充文本，不运行 Skill、不访问 MCP。result 字符串实测 2216 字符，外层为 `success=True data={…} error=None`；content 内含 persisted-output 包装，预览标题后是转义换行及完整虚构 JSON 首行，末尾测试标记未进入预览。模板文件 `.local/live/e4-wrapper-template.json` 仅保留脱敏结构。 | 大输出样本采集通过；未验证短输出或错误包装，尚未据此修改结果解析或进入阶段 F。 |
| E.4 大输出解析离线复验（2026-12-03） | Harness、fixture 和模拟 Agent01 已按官方大输出模板对齐；离线端到端确认案例来自配对的 bash 工具结果，运行时会话标识已入库。Python 92 项、前端 73 项、格式、lint、类型检查、生产构建及离线 E2E 通过，MAS 文件哈希与基线一致。 | 已验证成功的大输出路径；短输出和失败包装未验证，不作兼容。未重开真实案例，未进入 F。 |
| 阶段 F §3.4：Harness 首次真实案例（2026-12-03） | 一次新请求，案例 ER-73BDC13D9B；运行 completed，最终回答含案例编号。1 次 case.running、1 次 case.detected、1 次 case.fetched；占位与取回后的案例节点 ID 相同，案例节点的父节点是对应 bash，关联 observed。4 个步骤全部挂在案例下，与 4 条执行轨迹一致；证据账本和图谱证据片段均为 0。 | 真实链路及数据关联通过。尚未目视核对阶梯图和点击「依据」定位；本例不验证非空证据引用。未执行 §3.5。 |
| 阶段 F §3.4 页面反馈及本地复核（2026-12-03） | 用户看到「依据：零命中」及除预算外未见跳变。该标记统计取回案例的证据条目，不统计调用数。本地回放：4 步剩余调用 10→9→8→7→6，风险保持 0.742，不确定性保持 0.8；账本无证据。 | 空账本与页面一致；本例不能验证新增证据后的状态变化或非空引用定位。点击「依据」后的实际导航尚未确认。 |
| 阶段 F §3.4：案例导航复核（2026-12-03） | 用户确认点击「依据 零命中」可定位到 ER-73BDC13D9B 的案例节点。 | 本例案例导航通过；非空证据引用定位仍未验证。 |
| 阶段 F §3.5：网页重开回放（2026-12-03） | 用户确认关闭并重新打开网页后，原回答、案例 ER-73BDC13D9B 和调用树的 4 个步骤均可回看。 | 网页回放通过；不等同于后端服务重启恢复或未完成案例补拉。 |
| 阶段 F §3.5：服务重启后回放（2026-12-03） | 用户确认重启后原内容仍在；本机只读核对原回答仍含 ER-73BDC13D9B，关联为 observed，案例下仍有 4 个步骤。 | 已完成案例的重启恢复通过；本次未验证未完成案例自动补拉。 |
| 阶段 F §3.5：同工作区双对话并发隔离（2026-12-03） | 两条真实请求同时处于 running，最终均 completed。公共建筑节电 ER-274FF2A5E1、词汇学习迁移 ER-96210E839F 各取回一个案例；回答均含自己的编号且不含对方编号。两侧均为 observed，各自的 bash 下均有案例与 4 个步骤，步骤数与轨迹一致。每张运行图谱各有 11 条与本案例一致的声明，节点无交集，边未跨图。 | 本轮双对话隔离通过。两侧证据均为 0，未覆盖非空证据隔离；不据此推断账号并发上限。未补发请求。 |
| 阶段 F §3.5：平台日志对照（2026-12-03） | 经用户决定跳过，不再查询日志。 | 未核对；不影响已通过的真实链路、并发隔离和回放。 |
| 阶段 F §3.5：真实案例补拉窗口探测（2026-12-03） | 仅发一次获批请求。ER-E78EBA9A9B 于北京时间 09:59:12.140 被识别，09:59:28.839 对话运行结束，09:59:29.412 正常取回；识别至取回约 17.3 秒。复核时已完成，未在窗口内重启。 | 真实重启补拉未验证，非恢复失败。未补发请求、不改云端配置。 |


### §3.6 联调验收摘要（2026-12-03）

- **通过：** §6.1–6.3 的真实子 Agent 调用与本机完整链路、§6.4 的同会话路由与无轮询后台完成、阶段 E 的 Skill 可运行与真实案例完成、阶段 F 的案例识别与查回、空账本导航、两路并发隔离、网页回放及已完成案例重启恢复。E.3 的总耗时未取得，终答未完整呈现所有未决项；不判为报告完整性通过。
- **未验证：** 真实重启后的待拉案例自动补拉、真实会话过期接续、平台 `HealthyBusy` 响应、短输出及失败包装、非空证据引用定位和隔离、账号并发上限。平台日志标识比对按用户决定跳过。离线模拟不替代真实环境验收。
- **收尾检查：** Python 92 项、前端 73 项、Ruff 格式和 lint、mypy、离线端到端、Prettier 和生产构建通过；原 MAS 哈希与联调前相同。既有 Starlette 弃用和前端包体积警告不阻塞。
- **后续扩展（未安排实施）：** E0 的长期持久化等未完成部分；E1/E2 的本地资料桥接、检索和来源核验；E3 案例修订续跑；E4 记忆库；E5 打开本地原文；E6 自动续发及平台中断。是否为 Agent02 接入学术搜索，或先按空证据场景演示，由用户决定。
