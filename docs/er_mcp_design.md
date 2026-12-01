# 新版 MCP（er_mcp）设计与实施指引

2026-11-29。读者是 Codex。本文是新版 MCP 的执行合同：先按第 6 节逐段验证，把 Agent01 → Agent02～07 的整条链路打通；然后回到 `docs/skill_integration_guide.md`，完成 Skill 接入和平台联调。

## 0. 为什么要做新版 MCP（已定，不要重新论证）

- **原仓库调不通现在的子 Agent**。EvidenceRoute-MAS 的子 Agent 调用代码（`adapters/agentarts_runtime.py`）按最初的设计，用 `Authorization: Bearer` 调 `/runtimes/<名称>/invocations`。后来 Agent02～07 改成了 Managed Agents，入站认证是 IAM（仓库里的 `agent02_iam_check.py`、`agent02_managed_iam_check.py` 就是那次迁移时做的测试），但调用代码没有跟着改。所以原 MCP 原样部署，也跑不通科研案例。
- 用户的决定：
  1. **不打补丁，做一个新版 MCP**。原仓库的核心代码（调度器、证据账本、状态评估、场景策略、冲突校验、条件匹配、数据模型）**复制进新包，由我们维护**；外层按分层架构重新设计，重点是可扩展性和可维护性。
  2. **架构一次到位，功能分批交付**。第一批：IAM 调用子 Agent；原有 5 个工具（同步）；异步的 `start_case` / `wait_case`；事件查询；单实例存储。
  3. **存储先用 SQLite，接口预留**。存储层用 SQLAlchemy Core 实现，以后如果实测是多实例，换成 RDS 只需要改连接串、加驱动，代码结构不动。不新增付费资源。
- **截止时间是一周内**：第一批的目标是打通链路、能演示。第 3.4 节扩展点表里的能力都不进第一批；新的功能需求要先问用户。
- **第一轮只验证链路**：Agent04 看不到原文，可能把证据全部判为未核验，案例以「证据不足」结束。用户接受这种结果，它不算链路失败。
- **单个案例的上限**：子 Agent 调用不超过 10 次（`ER_MAX_AGENT_CALLS=10`），总时长不超过 20 分钟（`ER_CASE_MAX_S=1200`）。超时由 runner 强制停止：后续不再调用子 Agent，用已有的账本生成降级报告（复用调度器预算耗尽时的降级路径），`stop_reason` 记为 `STOP_TIME_LIMIT`，并写入 decisions_log。
- **知识库风险（必须实测）**：AgentArts 文档有 4 处写明，平台知识库「不支持在 Managed Agent 中创建的智能体中使用」。用户说平台上部署了知识库，但 Agent02 作为 Managed Agent 很可能挂不上，于是拿不到真实的 source_id 和原文，甚至可能编造来源。第 6.1 步必须核实这一点（判定方法见第 6 节）。这不阻塞打通链路，但结论要如实告诉用户。
- 原仓库 `E:\impfile\imp\ICT\EvidenceRoute-MAS\EvidenceRoute-MAS` **保持只读**，只作为历史参照和一致性测试的基准。镜像构建也不再依赖它。
- 本文取代了 `docs/implementation_plan.md` 里的两处：D13「MVP 原样部署原仓库 MCP」；扩展项 E0 的「只读 import + 子类」方案。E0 剩下的能力（桥接、续跑等）以后都在本架构上增加。这些都要记进 `docs/decisions_log.md`。

---

## 1. 设计原则

1. **领域核心零 IO**：调度、账本、状态评估是纯计算，不碰网络、数据库、环境变量。所有外部依赖都通过接口注入。
2. **扩展点都设计成正式接口，不靠子类覆写私有方法，也不 monkeypatch**。将来要加的东西都有明确的落点，见第 3.4 节表格。
3. **只有一种接口格式**：调用子 Agent 用官方 InvokeChat 格式，和 Harness 共用同一份签名器、SSE 解析和官方事件 fixtures，不各写一套。
4. **配置集中**：每个应用只有一个 pydantic-settings 对象。领域层和适配器层不读环境变量。
5. **与原仓库行为一致**：复制进来的核心代码，必须用一致性测试证明在 mock 模式下的决策和路由与原仓库完全相同（第 5.2 节）。之后对核心的任何修改都要有理由，并记进 decisions_log。

---

## 2. 仓库结构

```
Evidence_Harness/
  agentarts_client/            # 新增共享包：Harness 和 er_mcp 共用
    vendor/apig_sdk/           # 从 harness/adapters/agentarts/vendor 移过来
    signing.py                 # V11Signer（从 harness 移过来）
    sse.py                     # sse() / frames()（从 harness 移过来）
    invoke_chat.py             # InvokeChat 流式客户端（从 harness 移过来）
  contracts/                   # 原有
  harness/                     # 原有；改为从 agentarts_client 导入，删掉自己的副本
  er_mcp/
    domain/                    # 复制来的核心，纯计算
      models.py                # ← MAS schemas/models.py
      ledger.py                # ← core/evidence_ledger.py
      state.py                 # ← core/state_evaluator.py
      selector.py              # ← core/action_selector.py
      scenario.py              # ← core/scenario_policy.py
      conflict.py              # ← core/conflict_validator.py
      conditions.py            # ← core/condition_matcher.py
      orchestrator.py          # ← core/orchestrator.py（只做 3.2 节允许的改动）
      PROVENANCE.md            # 每个文件的来源路径、来源 sha256、改动摘要
    ports.py                   # AgentPort、CaseStore、RunObserver、CredentialProvider
    application/
      cases.py                 # CaseService：start / run_sync / wait / get / events
      runner.py                # 线程池执行器、租约续期、观察者 → 事件
    adapters/
      agents/
        prompts.py             # ← MAS 的 ACTION_INSTRUCTIONS、ACTION_AGENT、JSON 抽取函数
        managed_iam.py         # ManagedIamAgent：IAM + InvokeChat 调用子 Agent
        mock.py                # ← MAS agents/mock_agent.py
      store/
        sql.py                 # SqlCaseStore（SQLAlchemy Core；sqlite 现在用，RDS 以后用）
        migrations.py
      credentials.py           # EnvAkSkProvider（以后加 AgencyStsProvider）
    protocol/
      server.py                # FastAPI：POST /mcp、GET /health；无状态 JSON-RPC
      tools.py                 # 声明式工具注册表：名称、输入 schema、处理函数
      auth.py                  # 可选的 Bearer 校验（ER_MCP_API_KEY 为空时不校验）
    settings.py  container.py  cli.py
    tests/
  deploy/er_mcp/Dockerfile     # 新镜像；不再复制 MAS
  skills/evidenceroute/        # 按 skill_integration_guide 第 4 节
```

`deploy/mas_mcp/` 标记为废弃，保留目录，在里面放一个 README 说明改用 `deploy/er_mcp/`。

---

## 3. 各层设计

### 3.1 端口（`er_mcp/ports.py`）
- `AgentPort.invoke(action: Action, context: dict) -> AgentResult`：签名和 MAS 原来的 `AgentAdapter` 一样，这样领域层不用改。
- `RunObserver`：调度器的观察者接口，方法如下，默认是空实现：
  - `on_case_started(task)`
  - `on_step_started(step, action, agent_id, ledger_snapshot)`
  - `on_step_finished(step, result)`
  - `on_state(step, state_before, state_after, reason, priority)`
  - `on_case_finished(report)`
- `CaseStore`：
  - 案例：`create(task, run_token?) -> case_id`、`set_status(...)`、`save_partial(...)`、`save_result(...)`、`get(...)`；
  - 事件：`append_event(...) -> seq`、`events(case_id, after_seq, limit)`；
  - 租约：`renew_lease(...)`、`expire_stale(...)`。

  表结构**预先留好**这些字段：`revision`、`run_token`、`lease_owner`、`lease_expires_at`，供续跑和桥接用；第一批功能先不用。
- `CredentialProvider.credentials() -> (ak, sk, security_token | None)`。

### 3.2 领域层（复制来的核心）
**只允许下面三类改动**，每一处都写进 `PROVENANCE.md`：
1. import 路径改写，比如 `from core.x` 改成相对导入。
2. `EviRouteOrchestrator.__init__` 增加参数 `observer: RunObserver = NullObserver()`。在原来的关键位置调用观察者：每次 `_invoke` 前后、每次 `_trace` 生成之后、`run` 的开始和结束。**调度逻辑、阈值、停止条件一律不改**。
3. 删掉 `mock_mode` 用类名判断的写法，改成构造参数 `mock_mode: bool`，由容器根据配置传进来。

改完后，第 5.2 节的一致性测试必须通过。

### 3.3 应用层
- **`CaseService`**：
  - `start(task, run_token?)`：写库、发出 `case.queued` 事件、提交给 runner，然后立即返回 `case_id`。
  - `run_sync(task, max_wait_s)`：先 `start`，再等，最多等 `max_wait_s`。到了终态就返回完整报告；没到就返回 `{case_id, status:"running"}`。
  - `wait(case_id, timeout_s)`：状态变化、有新事件或到达终态时返回；返回内容包括 status、当前动作、最新的状态向量和阶段性账本摘要。
  - `get_*`：都只读存储，不依赖内存。
  - `events(case_id, after_seq, limit)`：按序号返回事件。
- **`runner`**：
  - 用 `ThreadPoolExecutor(CASE_WORKERS)` 执行调度器，并给它注入 `StoreObserver`，把观察者回调写成事件。
  - 执行期间每 10 秒续一次租约，租约有效期 30 秒。
  - 任何请求处理时发现有租约过期的 running 案例，就把它标成 `interrupted`。**不自动接管重跑**。
- **轮询与异常**：`CaseService._wait` 每 0.5 秒查一次并尊重剩余超时；同一服务实例的 `expire_stale` 调用用单调时钟和锁节流，起始间隔至少 5 秒。工具和 worker 异常在服务端 stderr 日志中记异常类型和栈位置，不输出原始异常文本或局部变量。worker 失败时 `result.error` 和 `case.finished.data.error` 记录同一通用错误。
- **事件类型**：`case.queued / case.started / step.started / step.finished / state.snapshot / case.finished`。统一结构为 `{seq, case_id, revision, type, ts_ms, data}`。
  - `step.started` 要带上行动作、Agent 和账本快照的摘要；
  - `step.finished` 要带耗时、成功与否、错误信息，以及子 Agent 的 `session_id` 和 `request_id`，方便到控制台日志里对照。

### 3.4 适配器层
- **`ManagedIamAgent`**（`AgentPort` 的 IAM 实现）：
  - 地址：每个子 Agent 一个完整的 InvokeChat 地址，配置项为 `AGENT02_CHAT_URL`～`AGENT07_CHAT_URL`，格式是 `.../runtimes/<名称>/invocations/v1/chat/completions`。动作和 Agent 的对应关系沿用 `prompts.ACTION_AGENT`。
  - 请求体：`query` 是动作指令加任务上下文，拼法照搬 MAS 原来的 prompt 构造。
  - 请求头：会话 ID 用 `X-Hw-Agentarts-Session-Id = "ER-" + case_id 去掉前缀 + "-" + agent编号 + "-" + step`，正则校验且长度不超过 64。`step` 是编排已有的步骤号，由 context 传入；CLI 探针用顺序编号。同一案例中同一 Agent 的不同步骤用独立会话，不累积历史；`X-Hw-Agentgateway-User-Id` 来自配置。请求用 `agentarts_client` 的 V11 签名，凭据来自 `CredentialProvider`，签名时带 `X-Sdk-Content-Sha256: UNSIGNED-PAYLOAD`。
  - 响应：用 `agentarts_client.invoke_chat` 读官方 SSE。共享 `agentarts_client` 的 `TurnAssembler`：正文 `chat.final`、`chat.usage_summary`、独立 `is_complete:true` 标记；空 `patch_segment` 保留 delta，`append` 追加、`replace_turn` 替换整轮（后两种按官方 API 参考实现，未实测）；`chat.error`、`chat.ask_user_question` 都当作失败，`AgentResult.error` 里写明事件类型和 error 字段。
  - 子 Agent 自己的工具调用（`chat.tool_call` / `chat.tool_result`）**汇总进 `AgentResult` 的扩展字段**，再由 `step.finished` 事件带出去，供以后在调用树里显示子 Agent 内部的步骤。
  - 结构化 JSON 用 `prompts` 里的原抽取函数来解析。
  - 每次调用的超时是 `AGENT_TIMEOUT_S`，默认 300 秒。网络异常、超时和平台错误**不自动重试**。唯一例外：完整回答不是合法 JSON 对象，或必需字段缺失/类型不符时，若案例预算还剩额度，在同一步的同一会话补发一次格式纠正，仍受原步骤剩余时限约束，并计入调用预算。
- **`MockAgent`**：复制原仓库的 `MockAgentAdapter`，本地开发、测试、一致性测试都用它。
- **`SqlCaseStore`**：SQLAlchemy Core，连接串配置项是 `ER_MCP_STORE_URL`，默认 `sqlite:////tmp/er_mcp.db`；启动时执行 `migrations.py` 建表，用 `CREATE IF NOT EXISTS`。
- **`EnvAkSkProvider`**：从配置里读 `HUAWEICLOUD_SDK_AK/SK`，`HUAWEICLOUD_SECURITY_TOKEN` 可选。

**扩展点一览**（以后要加的功能都按这张表落位，不改核心）：

| 将来的能力 | 落点 |
|---|---|
| 平台委托或临时凭证 | 新增 `AgencyStsProvider` 实现 `CredentialProvider` |
| 多实例共享状态 | 把 `ER_MCP_STORE_URL` 换成 RDS，再加驱动 |
| 本地资料补查和桥接（原 E1/E2） | 新增 `AgentPort` 装饰器 `LocalMaterialsAgent`，再加桥接工具 |
| 按原 case_id 续跑（原 E3） | `CaseService.continue_case`，配合已预留的 `revision` 字段 |
| 显示子 Agent 内部调用 | `step.finished` 已经带了汇总，Harness 侧展开显示就行 |
| 来源策略强制执行 | 新增 `AgentPort` 装饰器 `SourcePolicyAgent` |

### 3.5 协议层
- 无状态的 Streamable HTTP JSON-RPC：`initialize`、`notifications/*`、`ping`、`tools/list`、`tools/call`。
  - 不校验、也不拒绝平台加上的 `Mcp-Session-Id` 请求头；
  - 请求的 Accept 头必须包含 `application/json` 和 `text/event-stream`，这一点和原来一样；
  - `tools/call` 在线程池里执行。
- 工具注册表采用声明式写法：每个工具由 pydantic 输入模型、描述、处理函数三部分组成，`tools/list` 直接由注册表生成，不手写 schema。
- **第一批工具**：

| 工具 | 参数 | 行为 |
|---|---|---|
| `run_eviroute_case` | 与原仓库同名同参，另加可选的 `run_token` | `CaseService.run_sync`，最多等 `RUN_SYNC_MAX_S`（默认 840 秒，要比 Skill 里 bash 的 900 秒 timeout 短）。没跑完时返回 `{case_id, status:"running"}`，案例在后台继续执行 |
| `get_case_status` / `get_case_result` / `get_evidence_detail` / `get_execution_trace` | 与原仓库同名同参 | 返回结构**与原仓库一致**，Harness 现有的 `MasMcpCaseSource` 不用改就能用 |
| `start_case` | 同 run 的参数 | 立即返回 `{case_id, status:"queued"}` |
| `wait_case` | `case_id`、`timeout_s ≤ WAIT_MAX_S`（默认 50） | 见 3.3 节 |
| `get_case_events` | `case_id`、`after_seq`、`limit` | 按序号返回事件，供 Harness 以后实时画图用 |

- 鉴权：入站鉴权由平台（API Key）负责。`ER_MCP_API_KEY` 不为空时，额外校验 `Authorization: Bearer`，这个只在本地开发和测试时用。云端留空，原因见 skill_integration_guide 第 0 节。

### 3.6 配置（`er_mcp/settings.py`，唯一的配置入口）
- 子 Agent 地址：`AGENT02_CHAT_URL`～`AGENT07_CHAT_URL`。
- 凭据和区域：`HUAWEICLOUD_SDK_AK`、`HUAWEICLOUD_SDK_SK`、`HUAWEICLOUD_SECURITY_TOKEN?`、`AGENTARTS_REGION`（默认 cn-southwest-2）、`ER_USER_ID`。
- 运行模式：`ER_AGENT_MODE=managed_iam|mock`。
- 调度和执行参数：`ER_MAX_AGENT_CALLS`、`ER_MAX_ROUNDS`、`AGENT_TIMEOUT_S`、`CASE_WORKERS`（默认 4）、`RUN_SYNC_MAX_S`、`WAIT_MAX_S`。
- 存储和鉴权：`ER_MCP_STORE_URL`、`ER_MCP_API_KEY`。

`.env.example` 里列全所有配置项，值留空。

### 3.7 部署
`deploy/er_mcp/Dockerfile`：
- 基础镜像 `python:3.11-slim`，构建平台 **linux/arm64**；
- 只复制 `er_mcp/`、`agentarts_client/`，以及 `contracts/`（如果用到了）；
- 依赖用 `uv` 或 `pip` 按锁定版本安装；
- 监听 `0.0.0.0:8000`，路径 `/mcp`。

在 `docs/cloud_runbook.md` 里更新构建、推送、托管的步骤：
- 运行时入站认证选 API Key；
- 环境变量按 3.6 节填，`ER_MCP_API_KEY` 留空；
- 用户之前推送的 MAS 镜像不再使用，可以删掉以节省存储费用，删之前要问用户。

---

## 4. 对 Harness 的影响
- `harness/adapters/agentarts/` 里的签名、SSE 解析和 InvokeChat 客户端，**移到 `agentarts_client`**。Harness 改成从那里导入，行为不变，所有测试保持通过。
- Harness 现有的 `MasMcpCaseSource` 继续可用，因为 5 个工具的返回结构不变。等链路打通以后，再另开一批工作：新增 `ErMcpCaseSource`，用 `get_case_events` 实时画图，排队时间也有了真实值。这一批**现在不做**。
- skill_integration_guide 第 3 节里，统一用 Bearer 认证、改为 bash 识别 case_id 这两项仍然有效；第 2 节阶段 A 托管的镜像，改成 er_mcp 的镜像。

---

## 5. 测试要求

1. **单元测试**：
   - `ManagedIamAgent`：用官方 fixtures 构造 SSE 来驱动，覆盖成功、`chat.error`、`ask_user_question`、final 被截断、缺字段、超时；同时断言签名头和会话 ID 的格式。
   - 存储：用 sqlite 测 CRUD、事件序号连续、租约过期能被检测到。
   - 协议层：`tools/list` 能列出第一批全部工具；`Mcp-Session-Id` 请求头不会被拒；Accept 头校验；可选的 Bearer 校验。
   - CaseService：`start` → `wait` → 终态；`run_sync` 超时时返回 running。
2. **与原仓库的一致性测试（必须有）**：
   - 用 mock 模式，分别在原仓库（只读，`subprocess` 加上 `cwd=MAS_PATH`、`PYTHONDONTWRITEBYTECODE=1`、`EVIDENCEROUTE_DB` 指向临时目录）和 er_mcp 领域层上，各跑一遍 `datasets/demo_task.json` 和四个场景。
   - 比对 `decision`、`stop_reason`、`routing_summary.actions`、claims 和证据 id 集合。**必须完全一致**。时间戳、`case_id` 这类随机值不参与比较。
3. **观察者测试**：一个案例的 `state.snapshot` 事件数等于 trace 步数，`step.started` / `step.finished` 成对出现。
4. **Harness 回归测试**：移出 `agentarts_client` 之后，Harness 的 pytest、e2e、前端测试全部通过。
5. **MAS 哈希比对**：所有测试跑完后，确认原仓库没有被写入。

---

## 6. 逐段验证（每一步只引入一个新变量；前一步通过，才进入下一步）

> §6.3 的前置：提前完成 Skill 指引阶段 B 的本地 Harness 改造、阶段 C 的 4.2/4.3 无凭据脚本，以及 §6.0 离线回归。云部署、打包上传、发布仍依原顺序和批准门槛执行。若在本地用模拟 Agent01 触发 Skill，明确记录这是 §6.3 的本机替身；真实 Agent01 的 Skill 执行仍在 §6.5 验证。

| 步骤 | 内容 | 命令或地点 | 通过标准 | 是否发真实请求 |
|---|---|---|---|---|
| 6.0 | 第 5 节全部测试 | 本机 | 全部通过，包括一致性测试 | 否 |
| 6.1 | 逐个调子 Agent | `python -m er_mcp.cli probe-agents`：给 Agent02～07 各发一条它负责的动作指令，内容用最小任务上下文 | 6 个都返回 HTTP 200 和 `chat.final`，并且都能解析出该动作要求的 JSON 字段。记录每个 Agent 的耗时，以及 final_mode、是否有 tool_call 这些形状信息 | 是，执行前征得用户同意 |
| 6.2 | 本机进程内跑完整案例 | `python -m er_mcp.cli run-case --scenario paper_applicability --question …`（使用 `managed_iam` 模式和 sqlite） | 案例走到终态，`stop_reason` 不是预算耗尽类的异常；各动作都真的调用了对应的子 Agent；事件和 trace 一致。**这一步通过，就证明第 2 段（MCP → 子 Agent）是通的** | 是 |
| 6.3 | 本机起 MCP 服务，再用 Skill 脚本调用 | `uvicorn er_mcp.protocol.server:app`，用 `skills/evidenceroute/scripts/er_case.py run …` 调它 | 第一行输出含 case_id；`get_case_result` 拿到完整结果；Harness（本地 live 模式，`MAS_MCP_URL` 指向本机）能拉取并画出图 | 是 |
| 6.4 | 云端部署 | 按 3.7 节构建、推送、托管（每个云端动作都先征得用户同意），然后从本机调托管 MCP 跑一个案例 | 和 6.3 一样能通过；记录总耗时、有没有网关超时 | 是 |
| 6.5 | Agent01 经 Skill 调用 | 回到 skill_integration_guide 阶段 C～E | 在 Playground 里跑通真实案例 | 是 |
| 6.6 | Harness 端到端 | skill_integration_guide 阶段 F，加上 next_steps_guide 3.5、3.6 | 全部通过 | 是 |

**6.1 必须额外核实 Agent02 的检索来源**：
- 请用户在控制台查看 Agent02 的配置：「工具与 Skill」里有什么，有没有地方能关联知识库。
- 给 Agent02 发一条 `SEARCH_SUPPORT` 指令，主题选知识库里确实收录了的论文。然后检查返回结果：
  - `source_id` 是不是知识库里真实存在的文档标识；
  - `quote` 能不能在那篇论文里找到原文；
  - 有没有页码。
- 结论分三种，记进联调记录，并告诉用户：
  - 来自知识库，可以追溯到原文；
  - 来自联网搜索或模型自身知识，无法追溯；
  - 存在编造的来源。
- 如果结论是后两种，**不要擅自修改 Agent02**，把可选方案交给用户决定：
  - (a) 第一轮按「只验链路」继续；
  - (b) 链路打通后，把检索改到能挂知识库的地方。比如改用低代码智能体，或者把知识库内容导出，交给新版 MCP 的检索适配器使用。这一项属于扩展，要另外评估。

**6.1、6.2 失败时**：
- HTTP 401/403：检查签名、区域、AK/SK，以及签名时是否带了 `UNSIGNED-PAYLOAD`。
- 子 Agent 返回的内容解析不出 JSON：把脱敏后的原始回答记下来，交给用户判断是子 Agent 的提示词问题还是解析问题。**不要擅自改子 Agent 的配置**，也不要放宽解析规则来凑数。
- 子 Agent 发起追问：记录下来，交给用户。

**6.4 补充实测（待云端批准）**：
- 先做无模型路由对照：`get_server_info` 带同一 `X-Hw-Agentarts-Session-Id`（S1）两次、S2 一次、无会话头两次；记录 HTTP、实例 ID、启动时间和运行数。S1 两次命中同一实例且 S2 与之不同才开始案例；无头结果如实记录。`Mcp-Session-Id` 仅复用服务返回的值。
- 用 `start_case` 启动一个可观察的案例，拿到 `case_id` 后整整 5 分钟不发送轮询，再用同一 MCP 会话查状态和事件时间戳，确认后台是否继续执行；记录终态或中断原因。

**§6.3 前置实现**：
- `er_case.py run` 在初始化前生成 `erc-<uuid>`，整个案例复用 `X-Hw-Agentarts-Session-Id`。首行输出 `case_id`、`runtime_session_id` 和可空的 `mcp_session_id`。查询子命令需传 `--runtime-session`，仅在平台返回 MCP 会话时另传 `--mcp-session`。Harness 持久化并转发两个字段；它们与子 Agent InvokeChat 会话 ID 无关。
- 按《托管与运行智能体》的会话管理，当前 SQLite 仅在该会话沙箱中可见；默认空闲约 15 分钟后会话结束，Harness 必须在窗口内取回结果。长期持久化另行评估会话存储、SFS Turbo 或 RDS。
- `GET /ping` 返回 HTTP 200，按 runner 是否有运行中案例回答 `HealthyBusy` 或 `Healthy`；`get_server_info` 只返回实例标记、启动时间和运行中案例数。静默测试期间优先用已有的平台探测观测 Busy，不发送额外业务请求；无法观察则明确记录，不以诊断工具代替 `/ping` 实测。
- 超过 60 秒仍未被认领的 `queued` 案例标记为 `interrupted`，并测试与 worker 认领之间的竞态。

**6.4 凭据问题**：云端运行时需要能签名的凭据。先查运行时有没有委托或临时凭证的机制（文档里提到 `agentIdentity::getResourceSts`）：
- 有，而且第一批来得及实现：用 `AgencyStsProvider`；
- 没有，或者来不及：用一个**只拥有调用这 6 个子 Agent 权限**的 IAM 子用户 AK/SK，配置在运行时的环境变量里（DEW 托管）。

这一项要先征得用户同意。

---

## 7. 交付批次与提交
1. **批次 1**：`agentarts_client` 抽出，Harness 回归测试全部通过。
2. **批次 2**：领域层复制、`PROVENANCE.md`、观察者，以及一致性测试。
3. **批次 3**：端口、应用层、存储、mock 和 IAM 两个适配器、协议层、CLI，以及第 5 节其余测试。
4. **批次 4**：Dockerfile 和 runbook 更新。

每个批次按主题单独提交。提交说明先给用户确认，结尾加 `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`，不要 push。批次 1～4 完成并通过 6.0 之后，才开始 6.1。

## 8. 必须停下来问用户的情况
- 一致性测试不通过，而且原因不是随机值造成的。
- 6.1 中任何一个子 Agent 不能用 IAM 正常调用，或者返回的内容无法满足它负责的动作要求。
- 需要修改子 Agent 的配置或提示词、需要修改原仓库、需要新开付费资源（包括 RDS、SFS Turbo、DEW）。
- 云端运行时的签名凭据方案（6.4）。
- 删除之前推送的 MAS 镜像。

其他设计细节由你自行决定，但不能违反第 1 节的原则，并且要记进 `docs/decisions_log.md`。
