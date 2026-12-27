"""Exercise the model-facing tool through normal discovery, dispatch and session storage."""
import json
import time

import pytest

from agent.delegation_context import delegated_child_context
from agent.subagents.toolsets import DELEGATE_BLOCKED_TOOLS
from gateway.session_context import clear_session_vars, set_session_vars
from gateway.session_policy import build_policy, policy_turn_toolsets
from hermes_cli import loops
from tools.calls import handle_function_call
from tools.schemas import get_tool_definitions


def call(action, **kwargs):
    return json.loads(handle_function_call("loop_manage", {"action": action, **kwargs}))


@pytest.fixture()
def chat(tmp_path, monkeypatch):
    from pathlib import Path
    from hermes_cli.goals import manager as goals

    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("HERMES_HOME", str(home))
    goals._DB_CACHE.clear()
    tokens = set_session_vars(platform="local", source="gui", session_id="controller",
                              chat_id="here", chat_type="dm", profile="beta")
    try:
        yield "controller"
    finally:
        clear_session_vars(tokens)
        goals._DB_CACHE.clear()


def test_tool_grant(tmp_path):
    def granted(source="gui", params=None, disabled=()):
        config = {"platform_toolsets": {"cli": ["hermes-cli"]}, "agent": {"disabled_toolsets": list(disabled)}}
        policy = build_policy({"source": source, "cwd": str(tmp_path), **(params or {})}, config)
        return policy_turn_toolsets(None, policy, config, "controller")

    assert "session_loop" in granted()
    definitions = get_tool_definitions(enabled_toolsets=["session_loop"], quiet_mode=True,
                                       skip_tool_search_assembly=True)
    assert [d["function"]["name"] for d in definitions] == ["loop_manage"]
    assert "loop_manage" in DELEGATE_BLOCKED_TOOLS
    assert "session_loop" not in granted(params={"toolsets": []})
    assert "session_loop" not in granted(params={"toolsets": ["cronjob"]})
    assert "session_loop" not in granted(disabled=["cronjob"])
    assert "session_loop" not in granted(disabled=["session_loop"])
    assert "session_loop" not in granted("cli")  # independent batch workers


def test_deferred_lookup_and_call(chat):
    tools = ["session_loop"]
    results = json.loads(handle_function_call("tool_search", {"queries": ["loop_manage"]}, enabled_toolsets=tools))
    assert "loop_manage" in results["results"][0]["matches"]
    args = {"name": "loop_manage", "arguments": {"action": "start"}}
    assert "error" in json.loads(handle_function_call("tool_call", args, enabled_toolsets=["file"]))
    assert loops.load_loop(chat) is None
    assert json.loads(handle_function_call("tool_call", args, enabled_toolsets=tools))["changed"]
    assert loops.load_loop(chat).agent_managed


def test_delayed_progress_and_idempotent_dispatch(chat):
    assert call("status")["status"] == "none"
    before = time.time()
    assert call("start")["changed"] is True
    state = loops.load_loop(chat)
    assert state.agent_managed and state.interval_seconds == 900
    assert state.prompt == "检查下现在的进度如何"
    assert state.route == {"platform": "local", "chat_id": "here", "chat_type": "dm", "profile": "beta"}
    assert before + 900 <= state.next_due_at <= time.time() + 900
    assert state.max_ticks == loops.max_ticks_default()
    assert not loops.LoopManager(chat).is_due()
    assert call("start")["changed"] is False
    assert call("status")["next_due_at"] == state.next_due_at
    assert loops.load_loop(chat) == state
    assert call("stop")["changed"] is True
    assert call("stop")["changed"] is False
    assert not loops.LoopManager(chat).has_loop()
    assert call("start")["changed"] is True


def test_progress_config_and_explicit_interval(chat):
    from pathlib import Path

    (Path.home() / ".hermes" / "config.yaml").write_text("loops:\n  progress_interval_minutes: 21\n")
    assert call("start")["interval_seconds"] == 1260
    assert call("stop")["changed"]
    assert call("start", interval_minutes=5)["interval_seconds"] == 300
    before = loops.load_loop(chat)
    assert not call("start")["changed"]
    assert not call("update", interval_minutes=5)["changed"]
    assert loops.load_loop(chat) == before
    assert call("update", interval_minutes=12)["changed"]
    after = loops.load_loop(chat)
    assert after.current_delay == after.interval_seconds == 720
    assert after.next_due_at == pytest.approx(before.next_due_at + 420, abs=0.001, rel=0)
    assert after.route == before.route and after.created_at == before.created_at
    assert call("status")["interval_minutes"] == 12


def test_update_during_progress_wake_retains_claim(chat):
    # Hermes normalizes integer strings when dispatching schema-typed arguments.
    assert call("start", interval_minutes="2")["interval_seconds"] == 120
    state = loops.load_loop(chat)
    state.next_due_at = 1
    loops.save_loop(chat, state)
    assert loops.LoopManager(chat).fire_tick()
    claim = loops.load_loop(chat).queued_turn
    assert call("update", interval_minutes=8)["changed"]
    driver = loops.LoopManager(chat)
    assert driver.owns_tick(claim)
    before = time.time()
    driver.complete_tick("still working")
    state = loops.load_loop(chat)
    assert state.ticks_fired == 1 and not state.awaiting_response
    assert before + 480 <= state.next_due_at <= time.time() + 480


def test_invalid_changes_do_not_start_or_replace_a_loop(chat):
    for value in (0, -1, 1.5, None, True, "2m", 10**400):
        assert "error" in call("start", interval_minutes=value)
    assert "error" in call("update", interval_minutes=10)
    assert loops.load_loop(chat) is None
    manual = loops.LoopManager(chat).set("manual", interval_seconds=42)
    assert "error" in call("update", interval_minutes=12)
    assert loops.load_loop(chat) == manual
    loops.LoopManager(chat).clear()
    assert call("start")["changed"]
    assert "error" in call("update")
    assert "error" in call("stop", interval_minutes=12)
    paused = loops.LoopManager(chat).pause()
    assert "error" in call("update", interval_minutes=12)
    assert loops.load_loop(chat) == paused


def test_user_loop_and_pause_take_priority(chat):
    mgr = loops.LoopManager(chat)
    original = mgr.set("private manual wake", interval_seconds=120)
    for action in ("start", "stop"):
        result = call(action)
        assert not result["success"] and "private" not in str(result)
        assert loops.load_loop(chat) == original
    mgr.clear()
    assert call("start")["changed"]
    paused = loops.LoopManager(chat).pause()
    assert call("start")["status"] == "paused"
    assert "error" in call("stop")
    assert loops.load_loop(chat) == paused


def test_user_replaces_loop_during_stop(chat, monkeypatch):
    assert call("start")["changed"]
    meta = loops._get_session_db().state_meta
    replace = meta.replace

    def competing_write(key, expected, value):
        loops.LoopManager(chat).set("manual replacement", interval_seconds=300)
        return replace(key, expected, value)

    monkeypatch.setattr(meta, "replace", competing_write)
    assert "error" in call("stop")
    assert loops.load_loop(chat).prompt == "manual replacement"


def test_stop_during_a_tick_cannot_rearm(chat):
    assert call("start")["changed"]
    state = loops.load_loop(chat)
    state.next_due_at = 1
    loops.save_loop(chat, state)
    driver = loops.LoopManager(chat)
    assert state.prompt in driver.fire_tick()
    assert not call("start")["changed"]
    assert call("stop")["changed"]
    driver.complete_tick("still waiting")
    assert not loops.LoopManager(chat).has_loop()


def test_no_retarget_or_delegation(chat):
    assert "error" in call("start", session_id="other")
    assert "error" in call("start", prompt="/reset")
    with delegated_child_context("child"):
        assert "error" in call("start")
    assert all(loops.load_loop(sid) is None for sid in (chat, "child", "other"))


@pytest.mark.parametrize("changes", [{"platform": "telegram"}, {"cron_session": "true"},
                                     {"async_delivery": False}, {"chat_id": ""}, {"session_id": ""}])
def test_reject_noninteractive_and_unbound_sessions(chat, changes, monkeypatch):
    monkeypatch.setenv("HERMES_SESSION_ID", "controller")
    tokens = set_session_vars(**{"platform": "local", "chat_id": "here", "session_id": chat, **changes})
    try:
        assert "error" in call("start")
        assert loops.load_loop(chat) is None
    finally:
        clear_session_vars(tokens)


def test_missing_store_is_not_success(chat, monkeypatch):
    monkeypatch.setattr(loops, "_get_session_db", lambda: None)
    assert "error" in call("start")
