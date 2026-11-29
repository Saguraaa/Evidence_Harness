import json

import httpx
import pytest

from er_mcp.adapters.agents.managed_iam import ManagedIamAgent
from er_mcp.adapters.agents.prompts import ACTION_INSTRUCTIONS, EXPECTED_FIELDS
from er_mcp.adapters.credentials import EnvAkSkProvider
from er_mcp.domain.models import Action
from harness.tests.fixtures import invoke_chat_official as official


def test_each_action_instruction_declares_top_level_contract_fields() -> None:
    assert set(ACTION_INSTRUCTIONS) == set(EXPECTED_FIELDS) == set(Action)
    for action, expected in EXPECTED_FIELDS.items():
        assert all(key in ACTION_INSTRUCTIONS[action] for key in expected)


@pytest.mark.parametrize("array_shape", [True, False])
def test_dataset_probe_instruction_and_strict_result_type(array_shape: bool) -> None:
    def reply(req: httpx.Request) -> httpx.Response:
        query = json.loads(req.content)["query"]
        for text in (
            "findings 为对象数组",
            "dimension、status、severity、finding",
            "condition_gaps 为字符串数组",
            "unknown",
        ):
            assert text in query
        packet = json.dumps({"findings": [] if array_shape else {}, "condition_gaps": []})
        session, request = "ER-CASE-05-1", "request"
        events = [official.delta(session, request, packet), *official.closing_frames(session, request)]
        return httpx.Response(
            200,
            text="".join(official.frame_of(event) for event in events),
            headers={"content-type": "text/event-stream"},
        )

    client = ManagedIamAgent(
        {"Agent05": "https://test.invalid/invoke"},
        EnvAkSkProvider("ak", "sk"),
        "cn-southwest-2",
        "test",
        1,
        transport=httpx.MockTransport(reply),
    )
    result = client.invoke(Action.AUDIT_DATASET, {"task": {"case_id": "ER-CASE"}, "step": 1})
    assert result.success is array_shape
    if not array_shape:
        assert result.error == "缺少或类型不符的字段：findings"


def test_find_json_object_prefers_fence_and_first_valid_object() -> None:
    from er_mcp.adapters.agents.prompts import find_json_object

    assert find_json_object('说明 {"ignore": true}\n```json\n{"claims": []}\n```\n尾注 {x}') == {
        "claims": []
    }
    assert find_json_object('```\n{"claims": []}\n```') == {"claims": []}
    assert find_json_object('{bad} {"first": 1} {"second": 2}') == {"first": 1}
    assert find_json_object('{"claims": [],}') is None
    assert find_json_object("{'claims': []}") is None
    assert find_json_object('{"number": NaN}') is None
