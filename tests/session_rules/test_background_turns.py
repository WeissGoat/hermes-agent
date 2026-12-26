"""Legacy compaction copies can have a user role and no producer fields."""

import pytest

from session_rules.turns import _is_real_user_turn, user_originated_turn_view


@pytest.mark.parametrize("text", [
    "[Background process proc_1 heartbeat #2 — still running after 2m]",
    "[ASYNC DELEGATION BATCH COMPLETE — deleg_1]\n\n--- RESULT ---\ndone",
    "[IMPORTANT: Background process proc_1 finished with exit code 0]",
])
def test_legacy_notice_does_not_anchor_the_task_or_a_rewind(text):
    legacy = {"role": "user", "content": text}
    assert not _is_real_user_turn(legacy)
    assert user_originated_turn_view(legacy) is None
    for human in ({**legacy, "display_metadata": {"submission_id": "user-send"}},
                  {**legacy, "content": "Please explain " + text}):
        assert _is_real_user_turn(human)
        assert user_originated_turn_view(human)["content"] == human["content"]
