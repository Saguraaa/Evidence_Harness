import argparse
import json
from typing import Any

from er_mcp.container import Container, managed_agent
from er_mcp.domain.models import Action, ResearchTask, Scenario
from er_mcp.settings import Settings

PROBES = (
    Action.SEARCH_SUPPORT,
    Action.RUN_METHOD_AUDIT,
    Action.DECOMPOSE_CLAIMS,
    Action.AUDIT_DATASET,
    Action.RESOLVE_CONFLICT,
    Action.FINAL_SYNTHESIS,
)


def probe(settings: Settings, question: str) -> int:
    if settings.er_agent_mode != "managed_iam":
        raise ValueError("probe-agents 需要 ER_AGENT_MODE=managed_iam")
    client = managed_agent(settings)
    if not all(settings.agent_urls().values()):
        raise ValueError("请先在本机配置六个子 Agent 地址")
    task = ResearchTask.from_dict({"question": question})
    context: dict[str, Any] = {
        "task": task.to_dict(),
        "claims": [],
        "ledger": {},
        "state": {},
        "previous_results": [],
    }
    for step, action in enumerate(PROBES, start=1):
        result = client.invoke(action, {**context, "step": step})
        print(
            json.dumps(
                {
                    "agent_id": result.agent_id,
                    "action": action.value,
                    "success": result.success,
                    "latency_ms": result.latency_ms,
                    "error": result.error,
                    **result.observability,
                },
                ensure_ascii=False,
            )
        )
        if not result.success:
            return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="EvidenceRoute MCP local validation")
    commands = parser.add_subparsers(dest="command", required=True)
    probes = commands.add_parser("probe-agents")
    probes.add_argument("--question", required=True)
    run = commands.add_parser("run-case")
    run.add_argument("--question", required=True)
    run.add_argument(
        "--scenario", choices=[x.value for x in Scenario], default=Scenario.PAPER_APPLICABILITY.value
    )
    args = parser.parse_args()
    settings = Settings()
    if args.command == "probe-agents":
        return probe(settings, args.question)
    container = Container(settings)
    try:
        report = container.cases.run_sync({"question": args.question, "scenario": args.scenario})
        cid = report["case_id"]
        while report["status"] in {"queued", "running"}:
            container.cases.wait(cid, settings.wait_max_s)
            row = container.cases.get_result(cid)
            report = row["result"] or {"case_id": cid, "status": row["status"]}
        print(json.dumps(report, ensure_ascii=False))
        return 0 if report["status"] == "completed" else 1
    finally:
        container.close()


if __name__ == "__main__":
    raise SystemExit(main())
