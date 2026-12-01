---
name: evidenceroute
description: 在论文适用性、复现优先级、技术评审和论文冲突解释中运行科研证据案例，或查询案例状态、结果、证据详情和轨迹。普通聊天或简单论文定位不用此技能。
allowed-tools: bash
---

用 bash 执行 `python3 <本技能目录>/scripts/er_case.py <子命令>`，将 bash 超时设为 900 秒。若不知道目录，在可读目录内用 `find "$HOME" -path '*/evidenceroute/scripts/er_case.py'` 定位脚本。

- `run --question <问题> [--scenario paper_applicability|reproduction_priority|technical_review|paper_conflict] [--task-context <JSON对象>] [--constraints <JSON对象>] [--target-decision <目标>]`
- `wait --case-id <编号>`：继续等，最多 840 秒。
- `status --case-id <编号>`、`result --case-id <编号>`、`trace --case-id <编号>`。
- `evidence --case-id <编号> --evidence-id <证据编号>`。
- 以上查询必须加 `--runtime-session <运行时会话ID>`（使用 `run` 首行的 `runtime_session_id`）。只有首行的 `mcp_session_id` 非空时才另外加 `--mcp-session <会话ID>`。

第一行是摘要 JSON，之后是完整结果。`run` 会立即输出案例编号；若最后仍是 `running`，用 `wait` 接着等，不要重新 `run`。回答须保留 `case_id`，原样呈现 `decision`、`claims`、`evidence_id` 和 `unresolved_questions`，不把未核验内容说成已核验，不编造来源。退出码非 0 时如实转述 stderr 的错误类别，不模拟分析结果。
