from harness.events.redact import redact
from harness.services.case_fetch import detect_cases


def test_detection_prefers_complete_tool_json() -> None:
    detected = detect_cases(
        [
            (
                "chat.tool_result",
                {"tool_name": "mcp__run_eviroute_case", "result": '{"case_id":"ER-123456789A"}'},
            ),
            ("chat.delta", {"content": "ER-ABC"}),
            ("chat.delta", {"content": "DEF7890"}),
        ]
    )
    assert detected == {"ER-123456789A": "tool_result", "ER-ABCDEF7890": "text"}


def test_redacts_nested_secrets_paths_and_long_text() -> None:
    assert redact(
        {"nested": {"api_key": "private"}, "path": "C:/work/test/a", "text": "a" * 5000}, "C:/work/test"
    ) == {
        "nested": {"api_key": "***"},
        "path": "<workspace>/a",
        "text": "a" * 4096 + "…",
    }
