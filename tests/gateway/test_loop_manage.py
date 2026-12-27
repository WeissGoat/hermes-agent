"""A progress wakeup takes the same local route and profile as the dispatch."""
import asyncio
import json
import time

import pytest

from gateway.session_authorities import owner_scope
from gateway.session_local import create_local_session
from gateway.session_policy import policy_for_source, policy_turn_toolsets
from hermes_cli.loops import load_loop, save_loop
from tests.gateway.test_local_producer_admission import _Gateway
from tools.calls import handle_function_call


@pytest.mark.asyncio
@pytest.mark.parametrize("profile", ["primary", "secondary"])
async def test_agent_loop_returns_to_the_dispatching_desktop(tmp_path, monkeypatch, profile):
    gateway = _Gateway(tmp_path, monkeypatch)
    await gateway.start()
    turns, results = [], []

    async def model(*, message, session_id, history, source, **kwargs):
        turns.append((session_id, message))
        action = "start" if len(turns) == 1 else "stop"
        if profile == "secondary" and len(turns) == 2:
            action = "status"  # still waiting for a worker
        policy = policy_for_source(gateway.runner, source)
        enabled = policy_turn_toolsets(authority, policy, policy.config(authority, secrets=False), source.chat_id)
        args = {"action": action}
        if action == "start" and profile == "secondary":
            args["interval_minutes"] = 7
        result = await asyncio.to_thread(handle_function_call, "tool_call",
                                         {"name": "loop_manage", "arguments": args},
                                         enabled_toolsets=enabled)
        results.append(json.loads(result))
        return {"final_response": "ok", "history_offset": len(history), "agent_persisted": False,
                "messages": [], "api_calls": 1, "tools": [], "session_id": session_id}

    monkeypatch.setattr(gateway.runner, "_run_agent", model)
    try:
        authority = getattr(gateway, profile)
        with owner_scope(authority):
            sid = create_local_session(authority, gateway.connect(authority).actor, {
                "request_id": "desktop", "source": "gui", "cwd": str(tmp_path)}).session_id
        viewer = await gateway.watch(authority, sid)
        reply = await viewer.dispatch({"id": 1, "method": "prompt.submit", "params": {
            "session_id": sid, "input_id": "dispatch", "text": "dispatch workers"}})
        assert "result" in reply, reply
        await gateway.settled(authority, sid, 1)
        assert results and results[0].get("changed"), results
        with owner_scope(authority):
            state = await asyncio.to_thread(load_loop, sid)
            assert state.interval_seconds == (420 if profile == "secondary" else 900)
            assert state.next_due_at > time.time()
            assert state.route["platform"] == "local"
            # Advance only the test row. The gateway still claims and admits the real tick.
            before = time.time()
            state.next_due_at = before - 1
            await asyncio.to_thread(save_loop, sid, state)
            await gateway.runner._loop_wakeup_fire_one(
                sid, state, time.time(), set(), profile="beta" if profile == "secondary" else None)
            await gateway.settled(authority, sid, 2)
            assert [s for s, _ in turns] == [sid, sid]
            assert "检查下现在的进度如何" in turns[1][1]
            if profile == "secondary":
                rearmed = await asyncio.to_thread(load_loop, sid)
                assert rearmed.status == "active" and not rearmed.awaiting_response
                assert before + 420 <= rearmed.next_due_at <= time.time() + 420
                event = gateway.process_event(authority, sid, "completion", exit_code=0)
                assert await gateway.runner._deliver_completion_notification("[worker finished]", event)
                await gateway.settled(authority, sid, 3)
                assert turns[-1][0] == sid and "worker finished" in turns[-1][1]
            assert results[-1]["changed"]
            assert (await asyncio.to_thread(load_loop, sid)).status == "cleared"
    finally:
        await gateway.stop()
