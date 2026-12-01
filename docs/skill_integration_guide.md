# Skill 接入指引：让 er-orchestrator 通过 Skill 调用新版 MCP（er_mcp）

2026-11-29。读者是 Codex，任务是陪同用户完成本文全部流程。能在本地做的命令和代码修改由 Codex 直接做；需要用户在控制台操作、填写凭据或做判断时，Codex 给出逐步操作说明，然后等待用户反馈。

本文替代 `docs/next_steps_guide.md` 第 3.3 节中「把 MCP 挂到 Agent01」的部分。其余联调步骤（3.4～3.6）仍按 next_steps_guide 执行。`docs/implementation_plan.md` 第 2A 节的架构约定、第 10 节的停止条件，以及 next_steps_guide 里的硬约束，全部继续有效。

---

## 0. 背景与已定决策（不要重新论证）

**为什么要用 Skill**
- 查阅 `docs/AgentArtDocs/` 的结论：Managed Agents 的工具配置只有「内置工具」和「Skill」两类，没有挂载 MCP 的入口。用户已在控制台确认，没有 MCP 选项。
- 只能挂 MCP 的是低代码智能体；运行时托管智能体则通过网关在代码里调用 MCP。这两种都要重建 Agent01，所以不采用。

**接入方式**

Agent01 勾选一个自建 Skill `evidenceroute`，并开启内置工具 `bash`。调用链是：
1. Agent01 读取 `SKILL.md`；
2. Agent01 用 `bash` 执行 Skill 里的 `scripts/er_case.py`；
3. 脚本通过 HTTPS 发 JSON-RPC 请求，调用托管在 AgentArts 运行时上的 er_mcp（`/mcp`）。

**认证：MCP 运行时选「API Key」入站认证**
- 平台规定 API Key 认证的请求头是 `Authorization: Bearer <API Key>`（见《托管与运行智能体》4.4.2）。
- Skill 脚本和本机 Harness 都用同一把 Key、同一种请求头去调这个 MCP，这样就不会出现「本机能调、Agent01 调不了」。

**新版 MCP 自身的密钥（`ER_MCP_API_KEY`）在云端运行时留空**
- 入站校验由平台网关负责，避免网关透传 Bearer 头时再用另一把 Key 校验。新版 MCP 只在本地需要测试应用层认证时设置 `ER_MCP_API_KEY`。
- 阶段 B 改造时，现有旧版 mock 若仍被使用，保持其 `MCP_API_KEY` 配置及 Bearer 校验，不把旧变量用于新版容器。

**Harness 端调用 MCP 只保留一种认证格式：`Authorization: Bearer <MAS_MCP_API_KEY>`**
- 删除 `MAS_MCP_GATEWAY_AUTH` 和 IAM 签名分支，不再发送 `X-API-Key` 头。
- 本地 mock 和云端用同一套代码，符合「只有一种接口格式」的原则。

**调用树的变化**
- Agent01 侧看到的工具调用是 `bash`，不再是 `run_eviroute_case`。
- 识别 case_id 的规则改成：配对的 `chat.tool_call` 工具名为 `bash`，并且 `arguments.command` 里包含 `er_case.py run`，那么对应 `chat.tool_result.result` 里匹配到的 `"case_id": "ER-…"` 记为 `tool_result`（observed）。
- `er_case.py` 必须把 case_id 打印在**输出第一行**，这样即使输出被截断到 4096 字，case_id 也能被识别到。
- 模拟 Agent01 和测试数据要**同步改成这种形状**，测试和生产保持同一种格式。

**`er_case.py` 只用 Python 标准库**（urllib、json、argparse）。沙箱里有没有 pip、能不能装包都是未知数，所以不依赖第三方库。

---

## 1. 前置条件（开始前核对）

- [x] 第 3.2 步（普通多轮对话）已通过：模型认证问题已修好，`smoke_agent01 --live` 两轮都收到了 `chat.final`。没通过就先回去完成。
- [ ] 按 er_mcp 设计 §6.0～6.3 通过本地验证，新版 ARM64 镜像已通过本地 mock 冒烟。阶段 A 开始后，另行批准才推送新版镜像；已推送的旧 MAS 镜像不再使用。
- [x] 跑一遍 next_steps_guide 第 0 节的基线检查，全部通过。
- [x] 用 `scripts/mas_manifest.py` 生成 MAS 哈希快照，已经有的话可以沿用。

---

## 2. 阶段 A：托管 er_mcp（API Key 认证）

此阶段对应 er_mcp 设计 §6.4。推送镜像、创建或更新运行时、新开付费资源和首次真实请求，分别取得用户明确同意。旧 MAS 镜像不部署、不删除。

1. 按 [云端 Runbook](cloud_runbook.md) 构建、核验并推送新版镜像。在「智能体运行时」选择 MCP Server、该镜像、端口 `8000`、路径 `/mcp`，入站身份认证选 **API Key**（创建前再次确认；涉及 DEW 计费先征求同意）。
   - 运行时配置按 Runbook 及设计 §3.6：`ER_AGENT_MODE=managed_iam`，填写 `AGENT02_CHAT_URL`～`AGENT07_CHAT_URL`、区域和用户标识；出站 IAM 凭据方案按设计 §6.4 核实并由用户决定，凭据由用户填写。
   - **`ER_MCP_API_KEY` 留空**，由平台网关做入站校验。`ER_MCP_STORE_URL` 初次使用 `sqlite:////tmp/er_mcp.db`；多实例和持久化按实测处理。
2. 托管可用后，用户在本机 `.env` 填写外部完整 `/mcp` 地址（`MAS_MCP_URL`）和平台 API Key（`MAS_MCP_API_KEY`）。
3. **本机连通性验证**：阶段 B 完成前用只读取本机 `.env` 的临时探针发送 `Authorization: Bearer`，不输出 Key，不用旧 Harness 认证路径：
   - [ ] `initialize` 返回正常；
   - [ ] `tools/list` 列出九个工具（含只读 `get_server_info`）；
   - [ ] 查一个不存在的 `case_id`，`get_case_status` 返回 `found:false`；
   - [ ] 不带 `Authorization` 的请求被平台拒绝（401 或 403）；
   - [ ] 记录平台是否返回 `Mcp-Session-Id`，以及 `Authorization` 是否透传（如可判定）；
   - [ ] 按设计 §6.4 跑一个案例，验证结果可查，记录总耗时和网关超时情况。
4. 带 Key 仍出现 401 时，先核对完整外部地址、Bearer 请求头和容器内 `ER_MCP_API_KEY` 是否留空，区分网关与应用层拒绝。需要调整网络或增购资源时停下来问用户。

---

## 3. 阶段 B：Harness 端改动（本地完成，Codex 直接做）

> 顺序调整（2026-11-30）：先做本节的本地改造及阶段 C 的 4.2、4.3（仅无凭据的源码），用新版 er_mcp 的 mock 子 Agent 跑 §6.0，再跑 §6.3。§6.3 通过后才推进阶段 A 的云端部署；带凭据的打包、上传和发布仍按原顺序，须另行批准。

1. **MCP 调用认证统一**
   - 改动范围：`harness/adapters/mas_mcp/mas_mcp_case_source.py`、`harness/settings.py`、`harness/container.py`、`.env.example`，以及 `scripts/e2e_fake.py`、`scripts/dev.ps1` 里对 mock MCP 的调用。
   - 统一只发 `Authorization: Bearer <MAS_MCP_API_KEY>`，删掉 `MAS_MCP_GATEWAY_AUTH`、IAM 签名分支和 `X-API-Key`。
   - 本地 mock 使用新版 `er_mcp`、`ER_AGENT_MODE=mock`、`ER_MCP_API_KEY=dev-key`；原 MAS 仅供一致性测试。
2. **识别 case_id 改为 bash + er_case.py**（`harness/services/case_fetch.py`、`harness/services/runs.py`）：
   - 案例执行中占位：`chat.tool_call` 的 `tool_call.name == "bash"`，并且 `tool_call.arguments.command` 里包含 `er_case.py run` 时，创建「案例执行中」占位 span，挂在这个 bash 工具 span 下面。
   - 识别：上面这种 bash 调用对应的 `chat.tool_result`，在 `result` 里按 `"case_id"\s*:\s*"(ER-[0-9A-F]{10})"` 匹配，记为 `tool_result`。
   - 其他位置出现的 `ER-` 编号，仍然按 `text` 处理（inferred）。
   - 删掉按工具名 `run_eviroute_case` 判断的旧逻辑，不保留两套规则。
   - 前端的调用树、调用图里，bash 工具节点的显示名改成「科研案例（bash）」。判断依据是 span 数据里 `case_tool: true` 这个标记，由后端在识别时写入，前端不自己解析命令行。
3. **模拟 Agent01 和测试数据同步改成真实形状**（`fakes/fake_agent01.py`、`harness/tests/fixtures/invoke_chat_official.py`）：
   - 科研场景下，模拟 Agent01 发出 `chat.tool_call`，`tool_call.name="bash"`，`arguments={"command": "python3 <skill_dir>/scripts/er_case.py run --question '…' --scenario …", "timeout": 900}`。
   - 它要**真正执行仓库里的 `skills/evidenceroute/scripts/er_case.py`**（子进程方式，指向本地 mock MCP），把脚本的标准输出截断到 4096 字，作为 `tool_result.result`，`tool_name="bash"`。这样 Skill 脚本本身也被端到端测到了。
   - `#parallel` 场景：三个并发调用改成一个 `er_case.py run`，加上两个其他 bash 或 read_file 调用。`#hide_tool_calls`、`#permission` 等场景保持语义不变。
   - 删除所有以 `run_eviroute_case` 作为 Agent01 工具名的样例。
4. **测试**：
   - pytest：
     - bash+er_case.py 的 tool_result 能识别成 observed，包括输出被截断到 4096 字的情况；
     - 普通 bash 命令不会触发识别；
     - MCP 调用只发 Bearer 头。
   - e2e：所有场景按新形状通过，并且断言 case span 挂在 bash 工具 span 下面、关联方式是 observed。
   - 前端：显示名映射的单元测试。
5. **`docs/decisions_log.md`** 追加以下决策：改用 Skill 接入、MCP 认证统一为 Bearer、云端 `ER_MCP_API_KEY` 留空、识别规则改为 bash + er_case.py。

---

## 4. 阶段 C：Skill 包（本地完成）

### 4.1 目录（放在仓库里）
```
skills/evidenceroute/
  SKILL.md
  scripts/er_case.py
  references/usage.md        # 参数和输出格式说明，可选
```
`assets/endpoint.json` **不进仓库**：在 `.gitignore` 里加上 `skills/*/assets/endpoint.json`，打包时再生成。

### 4.2 SKILL.md
- YAML frontmatter：
  - `name: evidenceroute`：全小写，只用字母、数字和连字符，不超过 64 个字符；导入后不能改。
  - `description`：不超过 1024 个字符，用中文写清楚功能和触发条件。例如：论文适用性、复现优先级、技术评审、论文冲突解释这四类科研证据决策问题，要用本技能运行 EviRoute 案例；查询案例状态、结果、证据详情、执行轨迹时也用本技能。普通聊天和简单的论文定位不要用。
  - `allowed-tools: bash`（文档写明支持这个字段）。
- 正文（Markdown）要写清楚：
  - 怎么调用：用 bash 执行 `python3 <本技能目录>/scripts/er_case.py <子命令> …`，**bash 的 `timeout` 设为 900**。
  - 本技能目录的实际路径：等阶段 E 探测出来再写进来。在那之前，写一个用 `find` 定位脚本的方法。
  - 每个子命令的参数，参数和 MAS 工具一一对应：
    - `run`：`--question`（必填）、`--scenario`（四选一）、`--task-context`（JSON 字符串）、`--constraints`（JSON 字符串）、`--target-decision`；
    - `wait --case-id`：案例没跑完时，用它继续等待，最多等 840 秒（调用 er_mcp 的 `wait_case`，循环调用直到终态或超时）；
    - `status --case-id`；
    - `result --case-id`；
    - `evidence --case-id --evidence-id`；
    - `trace --case-id`。
  - 输出怎么读：第一行是摘要 JSON，后面是完整结果。
  - 回答时必须保留 `case_id`，必须原样呈现 decision、claims、evidence_id、unresolved_questions。不得把未核验的内容说成已核验，不得编造来源。这几条和提示词增补保持一致。
  - 失败怎么办：脚本退出码不为 0 时，把 stderr 里的错误类别如实告诉用户，不要自己去模拟分析。

### 4.3 scripts/er_case.py（只用标准库）
- 地址和 Key 的来源：先读环境变量 `ER_MCP_URL` / `ER_MCP_API_KEY`；读不到，再读同一个 Skill 目录下的 `assets/endpoint.json`（`{"url": "...", "api_key": "..."}`）。两处都没有，就报错退出，退出码 2。
- 请求：
  - `POST <url>`，请求头包括 `Content-Type: application/json`、`Accept: application/json, text/event-stream`、`Authorization: Bearer <key>`；
  - 先发 `initialize`、`notifications/initialized`，再发 `tools/call`；
  - 响应头里有 `Mcp-Session-Id` 的话，后续请求带上；
  - 同时兼容 JSON 和 SSE 两种响应格式，只解析 JSON-RPC 的 result；
  - 优先读 `structuredContent`，没有就读 `content[0].text`；
  - 超时：连接 15 秒，读取 900 秒。
  - `run` 的执行方式（er_mcp 版）：调用 `start_case` 拿到 case_id，**立刻打印第一行**（`status` 为 `running`），然后循环调用 `wait_case`，直到案例结束或累计等满 840 秒。案例结束时，用 `get_case_result` 拿完整结果，再打印一遍第一行摘要和完整结果。没跑完就以退出码 0 结束，第一行的 `status` 为 `running`。SKILL.md 里要写明：看到 `running` 时，用 `er_case.py wait --case-id <id> --runtime-session <runtime_session_id>` 继续等，**不要重新发起 run**。
- 输出：
  - **第一行**是一个紧凑的 JSON：`{"tool": "<MAS工具名>", "case_id": ..., "status": ..., "decision": ..., "summary": <截断到 300 字>, "evidence_ids_used": [...]}`。
  - `run` 子命令的第一行**必须以 `{"tool":"run_eviroute_case","case_id":"ER-…"` 开头**，保证截断后还能识别。
  - 第二行起，是缩进的完整结果 JSON。
- 错误：
  - 网络错误、401/403、JSON-RPC 错误、`isError` 结果，都写到 stderr，格式是一行 `{"error": "<类别>", "detail": "<脱敏后>"}`，退出码分别为 3、4、5。
  - 任何输出里都不能出现 Key。
- 测试：在 pytest 里用本地 mock MCP（Bearer dev-key）测一遍 `run` / `status` / `result`，再测一下缺配置时的退出码和第一行格式。

### 4.4 打包脚本 `scripts/build_skill.py`
- 从 `.env` 读取 `MAS_MCP_URL`、`MAS_MCP_API_KEY`，在**临时目录**里生成 `assets/endpoint.json`，然后打出 `.local/skill/evidenceroute.zip`。
- zip 里最外层是 `evidenceroute/` 文件夹，`SKILL.md` 在这个文件夹里。
- 打包时检查：
  - `name` 是否符合命名规则；
  - `description` 不超过 1024 字；
  - zip 不超过 10MB；
  - 里面没有 `__pycache__`、`.env`。
- 打包结果只能放在 `.local/`（已被 gitignore），**不要提交**。终端里只打印 zip 路径、文件数和大小，不打印 Key。

**凭据放在 Skill 里的风险，上传前必须让用户确认**：
- `endpoint.json` 会随 Skill 一起存进用户自己的 OBS 和 Skill 资产里。能看到这个 Skill 的人都能拿到这把 Key。
- 这把 Key 只能访问这一个 MCP 运行时。万一泄露，去运行时详情页换一把新的，再重新打包导入就行。
- 在阶段 D 编辑智能体时，如果发现控制台支持给智能体配置环境变量或托管凭据，就改用环境变量 `ER_MCP_URL` / `ER_MCP_API_KEY`，Skill 包里不再放 `endpoint.json`。这个结果要记进 decisions_log。

---

## 5. 阶段 D：平台上创建 Skill，并配置 er-orchestrator

每一步都由用户在控制台操作，Codex 给出逐步说明。保存或发布之前，都要先得到用户同意。

1. **检查委托的 OBS 权限**（《Managed Agents》4.5，表 4-22）：
   - 在 er-orchestrator「权限与访问控制」里找到委托名称，到 IAM 控制台查看这个委托有没有 `obs:bucket:headBucket`、`obs:bucket:listAllMyBuckets`、`obs:bucket:listBucket`、`obs:object:getObject`、`obs:object:getObjectVersion` 这几项权限。
   - 缺哪项，就按文档创建自定义身份策略，授权给这个委托。
   - 不做这一步，后面会报 `AgentArts.03002202`（从 Studio 导出 Skill 失败）。
2. **导入 Skill**：「我的资产 > Skill」→「导入」→「导入压缩包」，选择 `.local/skill/evidenceroute.zip`。导入失败时，对照文档「Skill 常见问题」检查：文件格式、10MB 上限、有没有 `SKILL.md`、name 和 description 的校验规则。
3. **检查运行环境的出网**：查看 er-orchestrator 关联的环境，出网网络是不是「公网访问」。
   - 是：直接往下走。
   - 是私网：沙箱里的 bash 访问不到公网上的 MCP 地址。这时要么新建一个公网环境再切换关联（**环境关联后不能修改**），要么把 MCP 改成私网访问。**停下来问用户**。
4. **编辑 er-orchestrator**（模型配置保持原样，已经跑通的 DeepSeek 不要动）：
   - 「工具与 Skill」：内置工具**只勾选 `bash`**。如果阶段 E 发现需要 `read_file`、`list_files` 来定位脚本，再加上这两个。不要勾选 `*`。
   - Skill：勾选 `evidenceroute`。
   - 系统提示词：把更新后的 `docs/agent01_prompt_addendum.md` 粘贴进去（见下方第 5 条）。
   - 会话空闲超时：调到 60 分钟以上，再把 `.env` 里的 `AGENT01_IDLE_TIMEOUT_S` 改成同样的值。
   - 保存，然后**发布或部署新版本**，配置才会生效。
5. **更新 `docs/agent01_prompt_addendum.md`**（Codex 修改）：
   - 把「调用 `run_eviroute_case`」改成「使用 `evidenceroute` 技能，通过 bash 运行 `er_case.py run`，bash 的 timeout 设为 900」；
   - 其他约束保持不变：保留 case_id，不编造来源，未核验的内容不能说成已核验，只在歧义会改变分析目标时才追问。
   - 改完给用户确认，再由用户粘贴进控制台。

---

## 6. 阶段 E：在 Playground 里测试（按顺序，前一步通过才进行下一步）

在「Managed Agents > 智能体 > Playground」里选择 er-orchestrator，每一步都开一个新会话。每一步的结果、关键的工具调用记录，都要请用户截图或复述给 Codex。原始日志如果含有凭据，必须先脱敏。

1. **探测沙箱环境**：发送「请用 bash 依次执行：`python3 --version`；`find / -name er_case.py -path '*evidenceroute*' 2>/dev/null`；`echo $HOME`，并原样返回输出」。
   - [ ] python3 可以用（版本 ≥3.8）；
   - [ ] 拿到了 Skill 脚本的实际路径。把这个路径写回 `SKILL.md` 和提示词增补，重新打包、重新导入、重新发布。如果路径每个会话都不一样，就在 SKILL.md 里保留用 `find` 定位的方法。
   - [ ] 记录 bash 工具调用在日志里的形状：`tool_call.name`、`arguments` 里 command 和 timeout 的字段名。
2. **连通性**：发送「请用 evidenceroute 技能查询案例 ER-0000000000 的状态」。
   - [ ] 智能体加载了这个技能，并且通过 bash 执行了 `er_case.py status`；
   - [ ] 返回 `found:false`，说明沙箱能访问托管 MCP，认证也通过了。
   - 失败时，按 stderr 里的错误类别处理：
     - 网络不通：检查出网配置；
     - 401/403：检查 endpoint 配置和请求头；
     - 没加载技能：按文档常见问题，检查 description 是否覆盖了这个请求场景，然后改 description、重新导入。
3. **真实科研案例**：发送一个论文适用性问题，最好附上论文标题和任务条件。
   - [ ] 智能体通过 bash 执行了 `er_case.py run`，并且等到了结果，没有因为超时被中断；
   - [ ] 回答里有 `case_id`，并且原样呈现了 decision、claims、evidence_id；
   - [ ] 记录：这一轮总耗时、bash 工具有没有超时、`tool_result` 有没有被截断，以及第一行是否完整。
   - 失败时：
     - bash 或 MCP 网关超时：经用户同意后，调低运行时环境变量里的 `EVIDENCEROUTE_MAX_AGENT_CALLS`；或者确认 bash 的 timeout 确实传进去了。
     - 子 Agent 报错：到 MCP 运行时的日志里排查，属于 MAS 侧的问题，记录下来，告诉用户。
4. **核对形状**：把探测到的真实形状和阶段 B 里模拟 Agent01、测试数据假设的形状逐项对比，包括 bash 的 `tool_call` 参数字段名、`tool_result` 的 `tool_name`、输出截断方式。有差别就三处同步修改（生产代码、fixtures、模拟 Agent01），重新跑全部测试，再记进 decisions_log。

---

## 7. 阶段 F：回到 Harness 做端到端联调

1. 用 live 模式启动 Harness，数据目录单独放在 `.local/live/`。执行 next_steps_guide 第 3.4 步，下面是按 Skill 方案调整后的通过标准：
   - [ ] 调用树里，Agent01 下面有一个「科研案例（bash）」工具节点，它下面挂着案例节点和全部步骤，关联方式是 **observed**；
   - [ ] 「案例执行中」的占位从 bash 调用开始计时，案例数据拉取到之后被替换掉；
   - [ ] Harness 能用同一把 Key 从本机拉到案例数据。如果一直返回 `found:false`，说明 Skill 调用和 Harness 查询落在了不同的实例上，按 cloud_runbook「待联调核实」第 1 条处理：确认是否单实例，或者经用户批准后改用 SFS Turbo 共享 `EVIDENCEROUTE_DB`；
   - [ ] 步骤数、阶梯图跳变点数、证据片段数都和 MAS 结果一致；从回答下方的「依据」能定位到调用、状态和证据。
2. 继续完成 next_steps_guide 的 3.5、3.6。

---

## MCP 会话与排队超时

- [x] `er_case.py run` 生成并全程发送 `X-Hw-Agentarts-Session-Id`；首行输出 `case_id`、`runtime_session_id` 和可空的 `mcp_session_id`。后续查询必须通过 `--runtime-session` 复用运行时会话；仅在平台实际返回 `Mcp-Session-Id` 时另外传 `--mcp-session`。Harness 从配对 bash 结果首行取值、保存并转发。
- [x] MCP 将超过 60 秒未被认领的 `queued` 案例标为 `interrupted`。
- [ ] §6.4 用 `get_server_info` 对比 S1/S2/无 `X-Hw-Agentarts-Session-Id` 的实例归属，以及 `start_case` 后不轮询 5 分钟时后台是否继续执行。实测结果分别入联调记录。

## 8. 必须停下来问用户的情况

- 运行时创建表单里，入站认证没有「API Key」选项，或者选了之后和本文描述的请求头不一样。
- 运行环境是私网，需要新建环境，或者要改网络配置。
- 委托缺少 OBS 权限，并且用户没有 IAM 授权的权限。
- 沙箱里没有 python3，或者 bash 被平台策略拦截了。
- 需要修改 MAS 原仓库，或者需要新开付费资源（包括 SFS Turbo）。
- 准备把带凭据的 Skill 包上传之前（见 4.4）。

其他细节（脚本参数命名、输出格式里的小调整、超时数值）由 Codex 自行决定，记进 `docs/decisions_log.md` 后继续。

---

## 9. 补充到 next_steps_guide「联调记录」表的项目

| 项目 | 实测结果 | 与假设是否一致 | 处理 |
|---|---|---|---|
| MCP 运行时 API Key 认证的请求头 | | | |
| Authorization 是否透传到容器 / 是否返回 Mcp-Session-Id | | | |
| Skill 导入结果 / 校验报错 | | | |
| 沙箱 python3 版本、Skill 脚本路径 | | | |
| bash 工具调用的 tool_call / tool_result 形状 | | | |
| 沙箱到 MCP 的连通性（found:false） | | | |
| 真实案例总耗时、bash 是否超时、输出是否截断 | | | |
| Harness 能否拉到 Skill 创建的案例（多实例） | | | |
