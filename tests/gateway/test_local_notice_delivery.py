"""Local producer delivery under durable admission, including a served profile."""

import asyncio

import pytest

from agent.completion_notices.local import distinct_producers, local_notice
from tests.gateway.test_local_producer_admission import _Gateway


def test_only_known_producers_can_coalesce():
    assert distinct_producers([None, "a", "a", None, "b"], lambda key: key) == [None, "a", None, "b"]


def test_short_or_unarchivable_completions_stay_intact(tmp_path):
    event = {"type": "completion"}
    text = "proc_a exit code 0\nCommand: echo ok\nOutput:\nok"
    assert local_notice(tmp_path, event, text) == text
    assert not (tmp_path / "cache").exists()
    (tmp_path / "cache").touch()
    text += "x" * 3000
    assert local_notice(tmp_path, event, text) == text


def test_async_failure_remains_visible_in_the_middle(tmp_path):
    text = "[ASYNC DELEGATION — group_1]\n" + "x" * 1000 + "\ns5b failed\n" + "y" * 1000
    brief = local_notice(tmp_path, {"type": "async_delegation"}, text)
    assert "s5b failed" in brief and len(brief) < 800
    [archive] = (tmp_path / "cache" / "completion-notices").glob("*.txt")
    assert archive.read_text(encoding="utf-8") == text


@pytest.mark.asyncio
async def test_repeated_and_new_processes_in_one_batch(tmp_path, monkeypatch):
    gateway = _Gateway(tmp_path, monkeypatch)
    await gateway.start()
    try:
        owner = gateway.secondary
        sid = gateway.create(owner, gateway.connect(owner), "view", "gui").session_id
        await gateway.watch(owner, sid)
        events = [
            gateway.process_event(owner, sid, "completion", process=name, exit_code=code, output=body)
            for name, code, body in [
                ("proc_a", 0, "result-A"),
                ("proc_a", 0, "result-A"),
                ("proc_b", 1, "failure-B"),
            ]
        ]
        results = await asyncio.gather(
            *(gateway.runner._enqueue_process_completion_notification(e["output"], e) for e in events)
        )
        assert all(results)
        await gateway.settled(owner, sid, 1)
        [turn] = gateway.turns
        assert turn.text.count("result-A") == turn.text.count("failure-B") == 1
        assert await gateway.runner._deliver_completion_notification("duplicate", events[0])
        renewed = dict(events[0], started_at=2.0)
        assert await gateway.runner._deliver_completion_notification("new run", renewed)
        await gateway.settled(owner, sid, 2)
        assert len(gateway.rows(owner, sid)) == 2 and "new run" in gateway.turns[-1].text
    finally:
        await gateway.stop()


@pytest.mark.asyncio
async def test_repeated_local_progress_is_silent_while_exit_survives(tmp_path, monkeypatch):
    gateway = _Gateway(tmp_path, monkeypatch)
    await gateway.start()
    try:
        owner = gateway.secondary
        sid = gateway.create(owner, gateway.connect(owner), "view", "gui").session_id
        await gateway.watch(owner, sid)
        for seq, body in enumerate(["progress 3/7", "progress 3/7", "progress 4/7"], 1):
            tick = gateway.tick(owner, sid, seq, output=body)
            tick["command"] = "large wrapper " * 200
            assert await gateway.drain(tick) == []
            if seq == 1:
                await gateway.settled(owner, sid, 1)
        await gateway.settled(owner, sid, 2)
        finished = gateway.process_event(owner, sid, "completion", exit_code=1)
        assert await gateway.runner._deliver_completion_notification("worker failed", finished)
        await gateway.settled(owner, sid, 3)
        assert len(gateway.rows(owner, sid)) == 3
        assert "progress 4/7" in gateway.turns[1].text and "worker failed" in gateway.turns[2].text
        assert all("large wrapper" not in x.text for x in gateway.turns)
    finally:
        await gateway.stop()


@pytest.mark.asyncio
async def test_long_local_result_is_recoverable_from_its_own_profile(tmp_path, monkeypatch):
    gateway = _Gateway(tmp_path, monkeypatch)
    await gateway.start()
    try:
        owner = gateway.secondary
        sid = gateway.create(owner, gateway.connect(owner), "view", "gui").session_id
        await gateway.watch(owner, sid)
        event = gateway.process_event(
            owner,
            sid,
            "completion",
            exit_code=1,
            command="wrapper " * 400,
            output="DETAILS-" + "x" * 1000 + "-reason for failure",
        )
        from agent.completion_notices.rendering import format_process_notification

        original = format_process_notification(event)
        assert await gateway.runner._deliver_completion_notification(original, event)
        await gateway.settled(owner, sid, 1)
        [turn] = gateway.turns
        assert "exit code 1" in turn.text and "reason for failure" in turn.text and len(turn.text) < 1100
        [artifact] = (owner.persistence.scope.profile_dir / "cache" / "completion-notices").glob("*.txt")
        assert str(artifact) in turn.text and artifact.read_text(encoding="utf-8") == original
        assert not (gateway.primary.persistence.scope.profile_dir / "cache" / "completion-notices").exists()
    finally:
        await gateway.stop()
