import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
MAS = Path(os.environ.get("MAS_PATH", ROOT.parent / "EvidenceRoute-MAS" / "EvidenceRoute-MAS")).resolve()
BASELINE = """
import json, sys
from agents.mock_agent import MockAgentAdapter
from core.orchestrator import EviRouteOrchestrator
print(json.dumps(EviRouteOrchestrator(MockAgentAdapter()).run(json.load(sys.stdin))))
"""


def case(name: str) -> dict[str, Any]:
    if name == "demo":
        return json.loads((MAS / "datasets/demo_task.json").read_text(encoding="utf-8"))
    questions = {
        "paper_applicability": "论文是否适用？",
        "reproduction_priority": "是否值得复现？",
        "technical_review": "技术方案是否可靠？",
        "paper_conflict": "论文结论为何不同？",
    }
    context = {"dataset": "Dataset-A", "task": "classification", "evaluation_metric": "F1"}
    if name in {"paper_applicability", "reproduction_priority"}:
        context["hardware"] = "RTX 4060"
    return {"scenario": name, "question": questions[name], "task_context": context}


def comparable(report: dict[str, Any]) -> dict[str, Any]:
    return {
        "decision": report["decision"],
        "stop_reason": report["stop_reason"],
        "actions": report["routing_summary"]["actions"],
        "claims": report["claims"],
        "ledger_ids": {row["evidence_id"] for row in report["evidence_ledger"]["evidence"]},
        "cited_ids": set(report["evidence_ids_used"]),
    }


@pytest.mark.parametrize(
    "name",
    ["demo", "paper_applicability", "reproduction_priority", "technical_review", "paper_conflict"],
)
def test_mock_domain_parity(name: str, tmp_path: Path) -> None:
    from er_mcp.adapters.agents.mock import MockAgentAdapter
    from er_mcp.domain.orchestrator import EviRouteOrchestrator

    assert (MAS / "core/orchestrator.py").is_file(), f"未找到 MAS 原仓库：{MAS}；可设置 MAS_PATH"
    task = {**case(name), "case_id": "ER-0000000001"}
    # A deterministic case ID keeps the mock evidence IDs directly comparable.
    baseline = subprocess.run(
        [sys.executable, "-X", "utf8", "-c", BASELINE],
        input=json.dumps(task),
        text=True,
        encoding="utf-8",
        stdout=subprocess.PIPE,
        check=True,
        timeout=20,
        cwd=MAS,
        env={
            **os.environ,
            "PYTHONPATH": "",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONDONTWRITEBYTECODE": "1",
            "EVIDENCEROUTE_MODE": "mock",
            "EVIDENCEROUTE_DB": str(tmp_path / "mas.db"),
        },
    )
    report = EviRouteOrchestrator(MockAgentAdapter(), mock_mode=True).run(task)
    assert report["mock_mode"] is True
    assert comparable(report) == comparable(json.loads(baseline.stdout))
