# AgentArts 联调 Runbook：部署 er_mcp

以 [er_mcp 设计指引](er_mcp_design.md) §6 的验证顺序为准。先完成本地测试（§6.0）和逐段验证（§6.1～6.3），再进入云端部署（§6.4）。下文的本地 mock 冒烟不需要真实凭据，也不代替 §6.1～6.3。

## 构建 Linux ARM64 镜像（本地，不推送）

在 Evidence_Harness 仓库根目录，用 PowerShell 执行：

```powershell
New-Item -ItemType Directory -Force .local/er-mcp-build | Out-Null
uv export --locked --no-dev --no-emit-project --format requirements.txt --output-file .local/er-mcp-build/requirements.txt
if ($LASTEXITCODE -ne 0) { throw '锁文件导出失败，停止构建' }
docker buildx build --platform linux/arm64 --provenance=false --load -f deploy/er_mcp/Dockerfile -t er-mcp:arm64-local .
if ($LASTEXITCODE -ne 0) { throw '镜像构建失败' }
docker image inspect er-mcp:arm64-local --format '{{.Os}}/{{.Architecture}}'
```

输出须为 `linux/arm64`。Dockerfile 专用忽略文件只放行锁文件导出的依赖清单和运行所需的三个代码目录（`er_mcp`、`agentarts_client`、`contracts`），不传送 `.env`、联调数据、测试缓存或原 MAS。pip 安装时校验导出依赖的哈希。

本地冒烟仅用 `ER_AGENT_MODE=mock` 启动容器，不加载 `.env`、不挂载宿主机数据。确认 `GET /health`、`GET /ping`；用同时含 `application/json` 和 `text/event-stream` 的 `Accept` 请求头对 `POST /mcp` 依次调用 `initialize`、`tools/list`（九个工具）、`tools/call` → `get_case_status`（不存在的 `case_id` 应返回 `found:false`）。本地通过不等于公网网关或 IAM 已验证。

## 推送与托管（§6.4，逐项取得用户同意）

1. 沿用已有的西南-贵阳一 SWR 组织 `llz-evidence`，给已验证的本地镜像打新版本标签。用户自行登录 SWR；获准后才上传。不要覆盖旧 MAS 镜像，也不要未经批准删除它。

   ```powershell
   $image = 'swr.cn-southwest-2.myhuaweicloud.com/llz-evidence/er-mcp:<版本>-arm64'
   docker tag er-mcp:arm64-local $image
   # 仅在用户明确同意推送后执行：
   docker push $image
   ```

   将 `<版本>` 替换成实际标签，记录推送返回的摘要。
2. 按 [Skill 接入指引](skill_integration_guide.md) 阶段 A，在「智能体运行时」选择 MCP Server，选择上述镜像，端口 `8000`，路径 `/mcp`，入站认证选 **API Key**。创建或更新运行时前再次确认；遇到新建付费资源、修改网络或新增授权，先停下来问用户。Managed Agent 不直接挂载 MCP。
3. 运行时配置如下。**入站 API Key 和出站 IAM 凭据不是同一份凭据**。由用户在控制台填写，凭据不能进入镜像、日志或 Git。已选择运行时委托；创建、绑定或授权前须另行同意。

   | 配置 | 填写原则 |
   |---|---|
   | `ER_AGENT_MODE` | `managed_iam` |
   | `AGENT02_CHAT_URL`～`AGENT07_CHAT_URL` | 各 Managed Agent 的完整官方 InvokeChat 地址 |
   | `ER_CREDENTIAL_SOURCE` | 云端填 `agency`，运行时绑定仅可调用目标子 Agent 的委托；不填写 AK/SK/token。每次调用向本机元数据服务取临时凭据，失败不回退。本地联调用 `env`。 |
   | `AGENTARTS_REGION`、`ER_USER_ID` | `cn-southwest-2`；填经过确认的用户标识 |
   | `ER_MAX_AGENT_CALLS`、`ER_MAX_ROUNDS`、`ER_CASE_MAX_S`、`AGENT_TIMEOUT_S` | 初次联调默认 `10`、`8`、`1200`、`300` 秒（后两项为时间） |
   | `CASE_WORKERS`、`RUN_SYNC_MAX_S`、`WAIT_MAX_S` | 默认 `4`、`840` 秒、`50` 秒 |
   | `ER_MCP_STORE_URL` | 初次使用 `sqlite:////tmp/er_mcp.db`；案例数据只存在于该会话的沙箱；默认空闲约 15 分钟后回收，Harness 须在窗口内拉取。长期持久化另行评估会话存储、SFS Turbo 或 RDS |
   | `ER_MCP_API_KEY` | **云端留空**，仅平台网关负责入站认证；本地开发可配置这个值测试应用层 Bearer |

## 托管端点验收（首个真实请求前另行确认）

1. 用户从运行时详情的「访问方式」复制完整外部调用地址（本次为 `/runtimes/{runtime_name}/invocations?endpoint=Latest`，保留查询参数，不自行拼接容器内的 `/mcp`），并取得平台 API Key，只填本机 `.env` 的 `MAS_MCP_URL`、`MAS_MCP_API_KEY`，不用发到聊天。联调数据另用 `HARNESS_DATA_DIR`（如 `.local/live/`）。
2. 先从本机验证 `Authorization: Bearer`：初始化、列九个工具、查不存在的案例；不带认证头应被网关拒绝。记下 `Mcp-Session-Id` 是否返回，以及请求头透传是否可判定。未完成阶段 B 时使用临时探针，不要用旧 Harness 认证路径推断网关行为。
3. 先用 `get_server_info` 对照 S1 两次、S2 一次、无会话头两次；仅 S1 稳定且 S2 实例不同才进入下一步。`X-Hw-Agentarts-Session-Id` 是沙箱路由头，`Mcp-Session-Id` 仅复用服务端返回值。
4. 再按 §6.4 跑一个案例，确认结果能查到、记录总耗时和网关超时表现；查不到已创建的案例时先核对同一端点及多实例路由，不擅自换存储或增购资源。
5. 通过后按 Skill 指引完成 Agent01 接入和 Harness 端到端验收。用户自行启动开发服务。按实测填写联调记录，结束后用 `scripts/mas_manifest.py` 对照起始快照，确认原 MAS 未变更。


## 联调实测结论（2026-12-03）

1. **案例查回与会话路由：通过。** 相同 `X-Hw-Agentarts-Session-Id` 两次命中同一实例；不同会话命中另一实例；不带该头的两次请求分别命中不同实例。本轮未观测到平台返回 `Mcp-Session-Id`，不自行生成该头替代运行时会话标识。若已创建的案例持续返回 `found:false`，先核对完整端点、同一个运行时会话标识及沙箱是否已回收，不直接判为案例运行失败；不擅自改存储或增购资源。
2. **入口认证与后台执行：通过。** 只读探测中无凭据返回 HTTP 401，使用 Bearer 可初始化和查询未知案例；新版可调用 `get_server_info`。同会话静默 5 分钟后成功查回真实案例，四步在静默期完成。平台探测 `/ping` 是否实际收到 `HealthyBusy` 未观测，不以本地测试替代云端结论。
3. **Agent01 → Skill → 托管 MCP → Harness：通过已测路径。** 真正的 bash 大输出被平台包装为预览，Harness 从预览首行提取案例和路由，不访问平台临时文件。单案例导航、双对话隔离、网页回放和已完成案例重启恢复均通过。短输出及失败包装未采集；真实中断后补拉未验证（离线通过）；真实会话过期接续未验证，未调整云端超时。平台日志标识比对按用户决定跳过；本次仅验证两路并发，不推断账号上限。
4. **证据与持久化边界。** 阶段 F 已检查的案例账本为空，可定位案例节点，但未验证非空证据的隔离或原文跳转。Agent02 未挂知识库。会话路由不等于长期持久化；如确有跨会话保存需求，再评估会话存储、SFS Turbo 或 RDS。

详见[联调记录与收尾](next_steps_guide.md)。
