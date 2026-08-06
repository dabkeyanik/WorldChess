import json

from app.telemetry import event


def test_structured_event_log_is_machine_parseable(caplog):
    with caplog.at_level("INFO", logger="worldchess.events"):
        event("game.test", session_id="session-1", move_count=4, ignored=None)
    payload = json.loads(caplog.records[-1].message)
    assert payload["event"] == "game.test"
    assert payload["session_id"] == "session-1"
    assert payload["move_count"] == 4
    assert "timestamp" in payload
    assert "ignored" not in payload
