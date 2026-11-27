from harness.events.redact import redact
from harness.services.case_fetch import detect_cases
from harness.tests.fixtures import invoke_chat_official as official


def test_detection_prefers_complete_tool_json() -> None:
    detected = detect_cases(
        [
            (
                "chat.tool_result",
                official.tool_result(
                    "s", "r", "mcp__run_eviroute_case", "t1", '{"case_id":"ER-123456789A"}'
                ),
            ),
            ("chat.delta", official.delta("s", "r", "ER-ABC")),
            ("chat.delta", official.delta("s", "r", "DEF7890")),
        ]
    )
    assert detected == {"ER-123456789A": "tool_result", "ER-ABCDEF7890": "text"}


def test_detection_reads_case_id_from_truncated_tool_result() -> None:
    report = '{"case_id": "ER-0A1B2C3D4E", "status": "completed", "claims": [' + "x" * 9000
    result = official.tool_result("s", "r", "run_eviroute_case", "t1", report)["result"]
    assert len(result) == official.RESULT_MAX
    detected = detect_cases(
        [("chat.tool_result", official.tool_result("s", "r", "run_eviroute_case", "t1", result))]
    )
    assert detected == {"ER-0A1B2C3D4E": "tool_result"}


def test_redacts_nested_secrets_paths_and_long_text() -> None:
    assert redact(
        {"nested": {"api_key": "private"}, "path": "C:/work/test/a", "text": "a" * 5000}, "C:/work/test"
    ) == {
        "nested": {"api_key": "***"},
        "path": "<workspace>/a",
        "text": "a" * 4096 + "…",
    }
