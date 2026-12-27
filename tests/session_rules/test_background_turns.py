"""Legacy compaction copies can have a user role and no producer fields."""

import pytest

from session_rules.turns import _is_real_user_turn, user_originated_turn_view
from session_rules.turns import repair_message_sequence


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


@pytest.mark.parametrize("kind", ["process_complete", "async_delegation_complete", "internal_notification", None])
def test_repair_keeps_delivery_boundaries_in_both_directions(kind):
    notice = {"role": "user", "content": "[Background process proc_1 heartbeat #2 — still running after 2m]",
              "display_kind": kind, "_row_id": 2}
    if kind:
        notice["content"] = "machine report"
    rows = [{"role": "user", "content": "before", "_row_id": 1}, notice,
            {"role": "user", "content": "after", "_row_id": 3}]
    assert repair_message_sequence(None, rows) == 0
    assert [r["_row_id"] for r in rows] == [1, 2, 3]
    assert [r["content"] for r in rows if _is_real_user_turn(r)] == ["before", "after"]


def test_legacy_cron_envelope_and_a_real_paste():
    text = "Cronjob Response: progress\n(job_id: 96af51e9fb40)\n-------------\n\nstatus"
    old = {"role": "user", "content": text}
    paste = {**old, "display_metadata": {"submission_id": "typed"}}
    assert repair_message_sequence(None, [old, paste]) == 0
    assert not _is_real_user_turn(old)
    assert _is_real_user_turn(paste)
    assert _is_real_user_turn({"role": "user", "content": "Cronjob Response: just a title"})
