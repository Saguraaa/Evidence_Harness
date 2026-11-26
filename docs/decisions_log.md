2026-11-25：开发端口为 Harness 8766、Fake 8767、MAS 8765、Vite 5173；本轮只启动本机 mock。
2026-11-25：测试和构建声明 pytest、ruff、mypy、vitest、React/Cytoscape 类型包和 React Vite 插件；用于验收及严格类型检查，不增加上线运行依赖。
2026-11-25：MCP 客户端直接实现计划允许的 JSON-RPC；保留服务端会话头，兼容原 MCP 的 JSON 和流响应。
2026-11-25：MAS 的 claim_evidence_debt 是按论断映射；阶梯默认显示该步最大债务，可展开 E/V/K/X；不填补缺失值。
