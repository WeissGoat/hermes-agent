"""Gateway completion watchers are armed at launch, not only after the turn ends.

A ``notify_on_complete`` process that finishes while its launching turn is still running
used to sit in ``pending_watchers`` until the post-turn drain, leaving the chat mute for
the whole turn (#112033).
"""

import json
import os
import time
from types import SimpleNamespace

import pytest

from gateway.session_context import clear_session_vars, set_session_vars
from terminal_backends import process_registry as processes
from terminal_backends.process_registry import ProcessRegistry, ProcessSession
from tools import terminal_tool_background as background
from tools.terminal_tool_background import _register_completion_watcher


def _proc_session():
    return SimpleNamespace(
        id="proc_active", watcher_platform="telegram", watcher_chat_id="123",
        watcher_user_id="u", watcher_user_name="Ada", watcher_thread_id="",
        watcher_message_id="", parent_session_id="",
    )


def _install_runner(monkeypatch, runner):
    import gateway.run as gateway_run
    monkeypatch.setattr(gateway_run, "_gateway_runner_ref", lambda: runner)


@pytest.mark.parametrize("adopted", [False, True])
def test_restart_immediately_after_arming_restores_one_routed_watcher(tmp_path, monkeypatch, adopted):
    """No subsequent job start or exit should be needed to flush the launcher's settings."""
    registry = ProcessRegistry()
    monkeypatch.setattr(processes, "process_registry", registry)
    monkeypatch.setattr(processes, "_checkpoint_path", lambda: tmp_path / "processes.json")
    _install_runner(monkeypatch, None)
    key = "agent:main:local:dm:origin"
    session = ProcessSession(
        id="proc_restore", command="work", task_id="task", started_at=time.time(),
        session_key=key, pid=os.getpid(), pid_scope="host", notify_on_complete=adopted,
    )
    registry._running[session.id] = session
    registry._write_checkpoint()
    monkeypatch.setattr(background, "_spawn", lambda *a, **kw: session)
    monkeypatch.setattr(registry, "_ensure_heartbeat_thread", lambda: None)
    tokens = set_session_vars(platform="local", source="gui", session_id="origin", chat_id="room",
                              session_key=key, thread_id="thread", message_id="start")
    try:
        if adopted:
            background._stamp_routing_if_gateway(registry, session, key)
        else:
            result = json.loads(background.spawn_background_process(
                command="work", env=SimpleNamespace(), env_type="local", effective_task_id="task",
                task_id="task", session_key=key, workdir=None, cwd=str(tmp_path), effective_pty=False,
                notify_on_complete=True, watch_patterns=None, approval_note=None, pty_disabled_reason=None,
                completion_output_chars=500, heartbeat_seconds=120,
            ))
            assert result.get("notify_on_complete"), result
    finally:
        clear_session_vars(tokens)
    successor = ProcessRegistry()
    assert successor.recover_from_checkpoint() == 1
    assert successor.recover_from_checkpoint() == 0
    [watch] = successor.pending_watchers
    assert watch["notify_on_complete"] and watch["platform"] == "local"
    assert (watch["session_key"], watch["parent_session_id"], watch["chat_id"]) == (key, "origin", "room")
    assert (watch["thread_id"], watch["message_id"]) == ("thread", "start")
    if not adopted:
        recovered = successor.get(session.id)
        assert (recovered.completion_output_chars, recovered.heartbeat_seconds) == (500, 120)


def test_live_gateway_arms_watcher_at_registration(monkeypatch):
    armed = []
    _install_runner(monkeypatch, SimpleNamespace(arm_process_watcher=lambda w: armed.append(w) or True))
    registry = ProcessRegistry()

    _register_completion_watcher(registry, _proc_session(), "agent:main:telegram:dm:123")

    assert [w["session_id"] for w in armed] == ["proc_active"]
    assert armed[0]["notify_on_complete"] is True and armed[0]["chat_id"] == "123"
    assert registry.pending_watchers == []


def test_watcher_stays_pending_without_a_serving_gateway(monkeypatch):
    """No runner (CLI-side import) and a runner that is not serving both keep the
    startup / post-turn drain path."""
    registry = ProcessRegistry()
    _install_runner(monkeypatch, None)
    _register_completion_watcher(registry, _proc_session(), "agent:main:telegram:dm:123")

    _install_runner(monkeypatch, SimpleNamespace(arm_process_watcher=lambda w: False))
    _register_completion_watcher(registry, _proc_session(), "agent:main:telegram:dm:123")

    assert [w["session_id"] for w in registry.pending_watchers] == ["proc_active", "proc_active"]
