"""Controller progress wakeups, using the current session's native /loop driver."""
from __future__ import annotations

import json
import logging

from tools.registry import registry

logger = logging.getLogger(__name__)
_ACTIONS = ("start", "status", "stop")


def _target() -> tuple[str, dict[str, str]]:
    from agent.delegation_context import is_delegated_child_process_context
    from gateway.session_context import async_delivery_supported, bound_session_env
    from gateway.session_policy import active_policy

    # Only the gateway's bound turn can authorize this route. In particular, don't fall
    # back to process env, caller-supplied session ids or a delegated child's parent.
    policy = active_policy()
    sid = bound_session_env("HERMES_SESSION_ID")
    route = {field: bound_session_env("HERMES_SESSION_" + field.upper())
             for field in ("platform", "chat_id", "chat_type", "thread_id", "user_id", "user_name", "profile")}
    if (not sid or route["platform"] != "local" or not route["chat_id"] or
            (policy is not None and policy.source not in {"gui", "tui"}) or
            is_delegated_child_process_context() or bound_session_env("HERMES_CRON_SESSION") or
            not async_delivery_supported()):
        raise PermissionError("An interactive local controller session is required.")
    return sid, {k: str(v) for k, v in route.items() if v}


def _manage(args, **kwargs):
    from hermes_cli.loops import LoopManager

    action = args.get("action")
    if action not in _ACTIONS or set(args) != {"action"}:
        return json.dumps({"success": False, "error": "Only action (start, status or stop) is accepted."})
    try:
        sid, route = _target()
        state, changed = LoopManager.manage_progress(sid, route, action)
    except PermissionError as exc:
        return json.dumps({"success": False, "changed": False, "error": str(exc)})
    except Exception:
        logger.warning("Could not manage the current session's progress loop", exc_info=True)
        return json.dumps({"success": False, "error": "Could not confirm loop state. Check status before retrying."})

    status = state.status if state and state.status != "cleared" else "none"
    result = {"success": True, "changed": changed, "status": status}
    if state and status in {"active", "paused"}:
        result.update(agent_managed=state.agent_managed, interval_seconds=state.interval_seconds,
                      next_due_at=state.next_due_at if status == "active" else None)
    return json.dumps(result)


registry.register(
    name="loop_manage",
    toolset="session_loop",
    schema={
        "name": "loop_manage",
        "description": (
            "Manage progress checks in this conversation after dispatching background work. "
            "start schedules the first check in 10 minutes and repeats every 10 minutes. "
            "Repeated starts preserve the timer and user pauses. status inspects it. "
            "stop ends the agent's checks when no work remains. Manual loops are protected."
        ),
        "parameters": {
            "type": "object",
            "properties": {"action": {"type": "string", "enum": list(_ACTIONS)}},
            "required": ["action"],
            "additionalProperties": False,
        },
    },
    handler=_manage,
    emoji="🔁",
)
