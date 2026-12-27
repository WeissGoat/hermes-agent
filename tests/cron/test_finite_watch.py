"""A finite, script-backed watch reports changes and pauses after confirmed delivery."""
import json

import pytest

from cron import jobs, scheduler, scheduler_authority
from gateway.config import GatewayConfig, Platform, PlatformConfig


@pytest.fixture
def watch(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    code = tmp_path / "scripts" / "status.py"
    code.parent.mkdir(exist_ok=True)
    code.write_text("print('status')", encoding="utf-8")
    config = GatewayConfig()
    config.platforms[Platform.TELEGRAM] = PlatformConfig(enabled=True)
    monkeypatch.setattr("gateway.config.load_gateway_config", lambda: config)
    sent, calls = [], []
    state = {"revision": "one", "complete": False}
    job = jobs.create_job(prompt="Summarize status", schedule="every 10m",
                          script=code.name, deliver="telegram:fixture")
    jid = job["id"]

    async def send(*args, **kwargs):
        sent.append(state["revision"])
        return {"success": not state.get("fail"), "message_id": "r", "error": "offline" if state.get("fail") else None}

    def script(*args, **kwargs):
        if "output" in state:
            return True, state["output"]
        signal = {k: state[k] for k in ("revision", "complete")}
        return True, f"sample {len(calls)}\n" + json.dumps({"hermesWatch": signal})

    def admit(job, *, pregate, **kwargs):
        early, prepared = pregate()
        if early is not None:
            return early
        calls.append(prepared["prerun_script"][1])
        return True, "archive", state.get("reply", state["revision"]), None

    monkeypatch.setattr("gateway.outbound.send._send_to_platform", send)
    monkeypatch.setattr(scheduler, "_run_job_script_with_claim_heartbeat", script)
    monkeypatch.setattr(scheduler_authority, "job_executes_in_gateway", lambda job: True)
    monkeypatch.setattr(scheduler_authority, "run_canonical_job", admit)

    def fire(*, manual=False):
        claimed = jobs.claim_job_for_fire(jid, manual=manual, return_job=True)
        assert isinstance(claimed, dict)
        assert scheduler.run_one_job(claimed)
        return jobs.get_job(jid)

    return jid, state, calls, sent, fire


def test_change_only_then_one_final_report(watch):
    jid, state, calls, sent, fire = watch
    fire()
    assert scheduler.drain_delivery_queue({}, None) == 1
    assert fire()["last_run_silent"]
    assert len(calls) == 1
    state.update(revision="two")
    fire()
    assert scheduler.drain_delivery_queue({}, None) == 1
    state.update(complete=True)
    assert fire()["enabled"]  # A queued report has not reached the user.
    assert scheduler.drain_delivery_queue({}, None) == 1
    saved = jobs.get_job(jid)
    assert (saved["state"], saved["enabled"]) == ("paused", False)
    assert len(calls) == 3
    assert sent == ["one", "two", "two"]
    assert jobs.resume_job(jid)["enabled"]


def test_first_tick_already_done_and_drain_precedes_bookkeeping(watch, monkeypatch):
    from cron import delivery_queue

    jid, state, calls, sent, fire = watch
    state.update(complete=True)
    enqueue = delivery_queue.enqueue

    def drain_inline(*args, **kwargs):
        queued = enqueue(*args, **kwargs)
        assert scheduler.drain_delivery_queue({}, None) == 1
        return queued

    monkeypatch.setattr(delivery_queue, "enqueue", drain_inline)
    assert fire()["state"] == "paused"
    assert sent == ["one"]
    assert calls == ["sample 0"]
    assert not jobs.claim_job_for_fire(jid)


def test_ordinary_job_text_and_invalid_signals_never_stop_the_schedule(watch):
    _, state, calls, sent, fire = watch
    for output in ("All done", '{"hermesWatch":{"revision":"x","complete":"false"}}', "All done"):
        state.update(output=output)
        assert fire()["enabled"]
        assert scheduler.drain_delivery_queue({}, None) == 1
    assert len(calls) == len(sent) == 3


def test_no_finish_on_manual_failed_or_obsolete_report(watch):
    jid, state, calls, _, fire = watch
    state.update(complete=True)
    fire(manual=True)
    assert scheduler.drain_delivery_queue({}, None) == 1
    assert jobs.get_job(jid)["enabled"]
    state.update(fail=True)
    fire()
    assert scheduler.drain_delivery_queue({}, None) == 1
    assert jobs.get_job(jid)["enabled"]
    state.update(fail=False)
    fire()
    jobs.update_job(jid, {"prompt": "A different watch"})
    assert scheduler.drain_delivery_queue({}, None) == 1
    assert jobs.get_job(jid)["enabled"]
    assert len(calls) == 3


def test_silent_or_archive_only_result_does_not_count_as_delivery(watch):
    jid, state, calls, sent, fire = watch
    state.update(complete=True, reply="[SILENT]")
    assert fire()["enabled"]
    state.pop("reply")
    jobs.update_job(jid, {"deliver": "local"})
    assert fire()["enabled"]
    assert scheduler.drain_delivery_queue({}, None) == 0
    assert len(calls) == 2
    assert not sent
