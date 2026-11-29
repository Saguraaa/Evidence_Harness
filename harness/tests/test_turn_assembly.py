import asyncio
import json
from pathlib import Path

import pytest

from agentarts_client.turn_assembler import TurnAssemblyError
from er_mcp.adapters.agents.managed_iam import ManagedIamAgent
from er_mcp.adapters.credentials import EnvAkSkProvider
from harness.tests.fixtures import invoke_chat_official as official
from harness.tests.test_official import R, S, Script, play

# Only event order and frame roles were transcribed from the seven sanitized live captures.
SEQUENCES = json.loads(
    Path(__file__).with_name("fixtures").joinpath("invoke_chat_live_sequences.json").read_text()
)


def replay(sequence):
    defaults = {official.name_of(event): event for event in official.all_events(S, R)}
    defaults["chat.tool_update"] = official.tool_update(S, R, "search", "t1", "in_progress")
    defaults["chat.tool_call"] = official.tool_call(S, R, "search", "t1", {})
    defaults["chat.tool_result"] = official.tool_result(S, R, "search", "t1", "{}")
    result = []
    for name in sequence:
        if name == "non-data":
            continue
        if name == "body-final":
            event = official.final(S, R)
        elif name == "completion-marker":
            event = official.final_marker(S, R)
        elif name == "chat.delta":
            event = official.delta(S, R, "片段")
        else:
            event = defaults[name]
        result.append(event)
    return result


def child():
    return ManagedIamAgent({}, EnvAkSkProvider("", ""), "cn-southwest-2", "test", 1)


@pytest.mark.parametrize("agent", SEQUENCES)
def test_live_sequence_assembles_in_both_consumers(agent, tmp_path):
    async def check():
        sequence = SEQUENCES[agent]
        events = replay(sequence)
        expected = "片段" * sequence.count("chat.delta")
        assert await child()._answer(Script(events), S, "test", {"tools": []}) == expected
        c, _, run_id = await play(Script(events), tmp_path)
        assert (await c.runs.row(run_id))["status"] == "completed"
        (row,) = await c.repo.query(
            "SELECT content FROM messages WHERE run_id=? AND role='assistant'", (run_id,)
        )
        assert row["content"] == expected

    asyncio.run(check())


@pytest.mark.parametrize(
    "malformed", ["only-marker", "marker-with-content", "marker-with-mode", "missing-marker"]
)
def test_bad_tail_is_rejected_in_both_consumers(malformed, tmp_path):
    async def check():
        marker = official.final_marker(S, R)
        events = replay(["chat.delta", "body-final", "chat.usage_summary"])
        if malformed == "only-marker":
            events = [marker]
        elif malformed == "marker-with-content":
            events += [{**marker, "content": "unexpected"}]
        elif malformed == "marker-with-mode":
            events += [{**marker, "final_mode": "patch_segment"}]
        with pytest.raises(TurnAssemblyError):
            await child()._answer(Script(events), S, "test", {"tools": []})
        c, _, run_id = await play(Script(events), tmp_path)
        assert (await c.runs.row(run_id))["status"] == "error"

    asyncio.run(check())
