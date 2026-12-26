"""Compaction can receive a model-facing copy with the producer's display fields omitted."""

from persistence.sqlite._holder import StoreHolder
from persistence.sqlite.conversation._store.messages import (
    append_message,
    archive_and_compact,
    get_messages,
    get_messages_as_conversation,
)
from persistence.sqlite.conversation._store.sessions import create_session


def test_carried_user_origin_follows_the_unchanged_row_only(tmp_path):
    metadata = {"display_text": "Done", "gateway_input_owner": "job"}
    with StoreHolder(tmp_path / "state.db") as db:
        create_session(db, "chat", source="desktop")
        for i, kind in enumerate(("process_complete", None, "internal_notification", "process_complete")):
            append_message(db, "chat", "user", "same", display_kind=kind,
                           display_metadata=metadata if kind else None, timestamp=100.0 + i)
            append_message(db, "chat", "assistant", "ok", timestamp=100.5 + i)
        tail = get_messages_as_conversation(db, "chat")
        for row in tail:
            row.pop("display_kind", None)
            row.pop("display_metadata", None)
        tail[4]["content"] = "edited"
        tail[6].update(display_kind="steer", display_metadata={"display_text": "new"})
        archive_and_compact(db, "chat", [{"role": "user", "content": "[summary]"}, *tail], tail_count=len(tail))
        users = [row for row in get_messages(db, "chat") if row["role"] == "user"][-4:]
        assert [(r.get("display_kind"), r.get("display_metadata")) for r in users] == [
            ("process_complete", metadata), (None, None), (None, None), ("steer", {"display_text": "new"}),
        ]
        assert "display_kind" not in tail[0]
