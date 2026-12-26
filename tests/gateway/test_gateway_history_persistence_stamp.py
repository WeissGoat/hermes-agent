from types import SimpleNamespace

import pytest

from agent.message_metadata import without_persistence_fields
from agent.session_persistence import _db_flush_collect
from gateway.run import _build_gateway_agent_history
from session_rules.turns import _is_real_user_turn


@pytest.mark.parametrize("kind", ["process_complete", "async_delegation_complete", "internal_notification", "steer"])
def test_gateway_replay_keeps_user_origin_for_compaction(kind):
    metadata = {"gateway_input_owner": "event-id", "display_text": "result"}
    stored = {"role": "user", "content": "same words", "message_uid": "original", "timestamp": 1.0,
              "display_kind": kind, "display_metadata": metadata}
    history, _ = _build_gateway_agent_history([stored, {"role": "assistant", "content": "ok"}])
    replay = history[0]
    assert replay["display_kind"] == kind
    assert replay["display_metadata"] == metadata
    assert _is_real_user_turn(replay) == (kind == "steer")
    assert {"display_kind", "display_metadata"}.isdisjoint(without_persistence_fields(replay))
    assert replay["display_metadata"] is not metadata


def test_db_flush_collect_does_not_recollect_gateway_history_rows():
    """Verify tool turn flushes do not re-append rebuilt user/assistant rows to state.db (#123462)."""
    stored = [
        {"role": "user", "content": "first", "_db_persisted": True, "timestamp": 1.0},
        {"role": "assistant", "content": "reply", "_db_persisted": True},
    ]
    history, _ = _build_gateway_agent_history(stored)
    new = {"role": "user", "content": "new"}

    agent = SimpleNamespace(
        session_id="s",
        _flushed_db_message_ids=None,
        _last_flushed_db_idx=0,
        _db_flush_scan_prefix=None,
        _persist_user_message_idx=None,
        _pending_cli_user_message=None,
    )
    _rows, msgs = _db_flush_collect(agent, list(history) + [new], None)

    assert msgs == [new]
