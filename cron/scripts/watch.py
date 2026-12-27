"""Change-only, finite watches for agent jobs. Only the pre-run script can opt in.

The final non-empty line names a stable revision and whether the watch is done.
Commit neither fact until delivery succeeds: a failed send must not consume a change.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from cron import extra_fire


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _definition(job: dict) -> str:
    # An edit while a run is in flight must not silence or pause the new watch.
    from cron.job_definition import JOB_DEFINITION_FIELDS  # health: allow PLC0415 -- imports cron.jobs

    return _digest({k: job.get(k) for k in JOB_DEFINITION_FIELDS | {"interpreter"}})


def observe(job: dict, output: str) -> str:
    """Stage a script's observation on this fire, or use the existing silent gate."""
    schedule = job.get("schedule")
    if (not output or "hermesWatch" not in output or extra_fire.is_extra(job)
            or not isinstance(schedule, dict) or schedule.get("kind") not in ("cron", "interval")):
        return output
    body, _, line = output.rstrip().rpartition("\n")
    try:
        signal = json.loads(line)
    except (ValueError, RecursionError):
        return output
    if not isinstance(signal, dict) or set(signal) != {"hermesWatch"}:
        return output
    watch = signal["hermesWatch"]
    if not isinstance(watch, dict) or set(watch) != {"revision", "complete"}:
        return output
    rev, done = watch["revision"], watch["complete"]
    if not isinstance(rev, str) or not rev.strip() or not isinstance(done, bool):
        return output

    definition = _definition(job)
    change = {"definition": definition, "revision": _digest(rev), "complete": done}
    if not done and change == job.get("watch_delivered"):
        return '{"wakeAgent": false}'
    job["_watch_observation"] = change
    return body.rstrip() or output


def record(job: dict, observation: dict | None, execution_id: str | None, now: str) -> None:
    """Inside mark_job_run's fire-owner fence. A queued send is still provisional."""
    job.pop("watch_pending", None)
    if not observation or observation.get("definition") != _definition(job):
        return
    if job["last_status"] == "delivery_queued" and execution_id:
        job["watch_pending"] = {"execution": execution_id, "observation": observation}
    elif job["last_status"] == "ok":
        _delivered(job, observation, now)


def settle(job: dict, execution_id: str, outcome: str) -> None:
    """Inside the same latest-execution check as the delivery status write."""
    pending = job.get("watch_pending")
    if not pending or pending.get("execution") != execution_id:
        return
    job.pop("watch_pending")
    if outcome == "delivered":
        record(job, pending["observation"], execution_id, job["last_run_at"])


def _delivered(job: dict, observation: dict, now: str) -> None:
    if not job.get("enabled") or job.get("state") != "scheduled" or extra_fire.queued(job):
        return
    if observation["complete"]:
        job.pop("watch_delivered", None)
        job.update(enabled=False, state="paused", paused_at=now, paused_reason="Watch completed and report delivered")
    else:
        job["watch_delivered"] = observation
