"""Only a committed rewind may retire work started by the inputs it removes."""
import asyncio
from types import SimpleNamespace

import pytest

from gateway.session_ancillary import process_snapshot
from gateway.session_authority import LiveSession, SessionAuthority
from gateway.session_context import clear_session_vars, set_session_vars
from gateway.session_controls import AuthorityConnection
from persistence_assembly import open_persistence, profile_scope
from terminal_backends import process_registry as processes
from tests.fixtures.storage_read import transcript_rows
from tests.fixtures.storage_seed import seed_messages, seed_session
from tests.gateway.test_local_producer_admission import _Gateway


def _spawn(registry, marker, route="route", owner="s"):
    # Identical commands and disordered clocks cannot establish ownership.
    tokens = set_session_vars(session_id=owner, session_key=route,
                              turn_event=SimpleNamespace(_gateway_input_owner=marker))
    try:
        proc = registry._new_session("worker", owner, owner, route, None)
    finally:
        clear_session_vars(tokens)
    proc.notify_on_complete = True
    registry._running[proc.id] = proc
    return proc


def _input(marker):
    return {"role": "user", "content": "same prompt", "display_metadata": {"gateway_input_owner": marker}}


@pytest.mark.asyncio
async def test_rewind_stops_only_discarded_owners_once_after_commit(tmp_path, monkeypatch):
    registry = processes.ProcessRegistry()
    monkeypatch.setattr(processes, "process_registry", registry)
    with open_persistence(profile_scope(home=tmp_path)) as db:
        seed_session(db, "s", "test")
        first, cut, _later = seed_messages(db, "s", _input("dispatch"), _input("edit"), _input("later"))
        epoch = db.runtime.begin_epoch(instance_id="owner")
        runner = SimpleNamespace(_draining=False, _evict_cached_agent=lambda route: None)
        authority = SessionAuthority(runner, profile_id="owned", instance_id="owner", epoch=epoch, persistence=db)
        authority.sessions["s"] = LiveSession(None, "route")
        owner = AuthorityConnection(authority, object(), {"user_id": "human"})
        earlier = [_spawn(registry, "dispatch") for _ in range(5)]
        removed = [_spawn(registry, marker) for marker in ("edit", "later")]
        _spawn(registry, "edit", route="elsewhere")
        _spawn(registry, "edit", owner="another")
        _spawn(registry, "")
        _spawn(registry, "archived")
        _spawn(registry, "edit").exited = True
        calls = []

        def stop(pid, *, source, consume_output):
            calls.append((pid, source, consume_output, [m["id"] for m in transcript_rows(db, "s")]))
            registry._running[pid].exited = True
            registry._running[pid].termination_source = source
            return {"status": "killed"}

        monkeypatch.setattr(registry, "kill_process", stop)
        params = dict(session_id="s", request_id="edit", operation="rewind", expected_revision=0,
                      expected_generation=0, payload={"target_message_id": cut})

        async def send(**changes):
            return await owner.dispatch({"id": 1, "method": "session.mutate", "params": {**params, **changes}})

        try:
            refused = await send(expected_revision=99, request_id="refused")
            assert "error" in refused and not calls
            reply = await send()
            assert reply["result"]["rewound_count"] == 2
            assert await send() == reply
            assert sorted(calls) == sorted((p.id, "session.rewind", True, [first]) for p in removed)
            assert all(not registry.is_completion_consumed(p.id) for p in earlier)
            dock = process_snapshot(authority, SimpleNamespace(session_id="s"), None, [], {"s"})
            visible = {p["session_id"] for p in dock}
            assert all(p.id in visible for p in earlier)
            assert all(p.id not in visible for p in removed)
        finally:
            await owner.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("profile", ["primary", "secondary"])
async def test_desktop_edit_preserves_previous_turn_callback(tmp_path, monkeypatch, profile):
    """Drive the real turn context and admission path on both homes, without a model call."""
    gateway = _Gateway(tmp_path, monkeypatch)
    await gateway.start()
    registry = processes.ProcessRegistry()
    monkeypatch.setattr(processes, "process_registry", registry)
    workers, stopped, turns = [], [], []

    async def model(*, message, session_id, session_key, history, **kwargs):
        turns.append(message)
        if len(turns) <= 2:
            proc = await asyncio.to_thread(registry._new_session, "worker", session_id, session_id, session_key, None)
            proc.notify_on_complete = True
            registry._running[proc.id] = proc
            workers.append(proc)
        # Let the gateway write its own user row, including the actual input owner.
        return {"final_response": "ok", "history_offset": len(history), "agent_persisted": False,
                "messages": [], "api_calls": 1, "tools": [], "session_id": session_id}

    def stop(pid, **kwargs):
        stopped.append(pid)
        return {"status": "killed"}

    monkeypatch.setattr(gateway.runner, "_run_agent", model)
    monkeypatch.setattr(registry, "kill_process", stop)
    try:
        authority = getattr(gateway, profile)
        sid = gateway.create(authority, gateway.connect(authority), "desktop", "gui").session_id
        client = await gateway.watch(authority, sid)
        for i in (1, 2):
            reply = await client.dispatch({"id": i, "method": "prompt.submit", "params": {
                "session_id": sid, "input_id": f"in-{i}", "text": "check progress"}})
            assert "result" in reply, reply
            await gateway.settled(authority, sid, i)
        assert len(workers) == 2
        rows = [m for m in transcript_rows(authority.persistence, sid) if m["role"] == "user"]
        assert [p.gateway_input_owner for p in workers] == [r["display_metadata"]["gateway_input_owner"] for r in rows]
        row = authority.persistence.sessions.get(sid)
        reply = await client.dispatch({"id": 3, "method": "session.mutate", "params": {
            "session_id": sid, "request_id": "cut", "operation": "rewind",
            "expected_revision": row.runtime_revision, "expected_generation": row.runtime_generation,
            "payload": {"target_message_id": rows[1]["id"]}}})
        assert "result" in reply, reply
        assert stopped == [workers[1].id]
        event = gateway.process_event(authority, sid, "completion", process=workers[0].id, exit_code=0)
        assert await gateway.runner._deliver_completion_notification("[worker finished]", event)
        await gateway.settled(authority, sid, 3)
        assert len(turns) == 3 and "worker finished" in turns[-1]
    finally:
        await gateway.stop()
