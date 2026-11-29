# 领域代码来源

来源为只读 EvidenceRoute-MAS 仓库。SHA-256 为复制前源文件的原始字节摘要。路径相对各自仓库根（本仓库列相对 `er_mcp/`）。

| 本仓库 | MAS 来源 | 源 SHA-256 | 改动 |
|---|---|---|---|
| `domain/models.py` | `schemas/models.py` | `6ade0dbd1b9c73856df71e0f00bbc00f3633d2e5a35d1209751df6874e0e1672` | 导入路径与格式调整，逻辑不变。 |
| `domain/ledger.py` | `core/evidence_ledger.py` | `6894bffe2bbb35c4b4d7846a09018f8b0f88d834bf483190b45a7cab72d5a2c7` | 导入路径与格式调整，逻辑不变。 |
| `domain/state.py` | `core/state_evaluator.py` | `41e7d9ec6b4584261d59fa2655fb9035016f848a504081decbdddde15f8c8dda` | 导入路径与格式调整，逻辑不变。 |
| `domain/selector.py` | `core/action_selector.py` | `25021e365e946b0d3b2e13c078a9996d1f7db7c163aa479c725910937c180930` | 导入路径与格式调整，逻辑不变。 |
| `domain/scenario.py` | `core/scenario_policy.py` | `b1fbd6215d012f9963f85d73af856d55d7d5f8b644546849bbefb0e5f79b17bf` | 导入路径与格式调整，逻辑不变。 |
| `domain/conflict.py` | `core/conflict_validator.py` | `2b9fd8b63e5b1b90f304493c2ad1c3d0eaf021a873accb0e6ab0bb14d6e819c7` | 导入路径与格式调整，逻辑不变。 |
| `domain/conditions.py` | `core/condition_matcher.py` | `14bf78c510db6b02ca357676eca6bba63b1a93a1c35c82d85f3e6befd702858d` | 导入路径与格式调整，逻辑不变。 |
| `domain/orchestrator.py` | `core/orchestrator.py` | `2744d949418485e79fb6ecee0fba126c90725a244573e4a829b2216abf5d2374` | 改用 AgentPort 与显式 mock_mode；在案例边界、调用前后及 trace 生成后发出观察通知；调度不变。 |
| `adapters/agents/mock.py` | `agents/mock_agent.py` | `a81764825ca3eeb5315a1675a5d2f92cb36b380aa5a593264e7b6a5df316fe35` | 导入路径调整，与领域观察者共享原有 action → Agent 映射；模拟结果不变。 |
| `domain/routing.py` | `adapters/agentarts_runtime.py` | `3fbb808ceb39e669f718af8d27a24cb8e463d340ca189578cdd13eb759b0d9bb` | 只提取 ACTION_AGENT 映射；不复制旧协议或网络调用。 |
| `ports.py` | `agents/base_agent.py` | `627e91bc44a17405ad18e6f6583cd4cd9809fc82c13293a9b141bf33f9f90d40` | 保留 invoke 签名，重命名为 AgentPort；新增观察者协议和空实现。 |
| `adapters/agents/prompts.py` | `adapters/agentarts_runtime.py` | `3fbb808ceb39e669f718af8d27a24cb8e463d340ca189578cdd13eb759b0d9bb` | 保留动作指令、上下文拼接和 JSON 对象抽取；增加动作必需字段检查，不移植旧传输。 |

批次 3：`domain/models.py` 为 AgentResult 增加可选观测元数据；`domain/orchestrator.py` 增加 runner 注入的时限判断，超时走既有规则化报告路径。默认不注入时限时保持原调度。

2026-11-29：有意修订 `adapters/agents/prompts.py` 内八项源动作指令，对照原仓库 `docs/agent_prompts.md`、`EXPECTED_FIELDS` 和领域消费者，明确字段及元素类型。真实 Agent05 曾把 `findings` 返回为对象，故对 `AUDIT_DATASET` 明确要求对象数组、`condition_gaps` 字符串数组和 `unknown`。不修改源仓库、领域规则及校验合同。
