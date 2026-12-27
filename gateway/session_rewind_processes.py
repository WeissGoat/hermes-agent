"""Process cleanup for a rewind, inside the session's serialized writer."""
import logging
import sys

from gateway.session_ancillary import _compression_lineage, physical_target

logger = logging.getLogger(__name__)


def rewind_processes(authority, ref, store, target_id):
    """Resolve spawning inputs on the active tip BEFORE the write retires them.

    The receipt transaction checks that the cut still names an active user row.
    Never use start times, command text, or a renderer-local ordinal as proof.
    A missing marker (including a pre-upgrade process) leaves the process alone.
    """
    live = authority.sessions.get(ref.session_id)
    module = sys.modules.get('terminal_backends.process_registry')
    if live is None or module is None:
        return []
    registry = module.process_registry
    with registry._lock:
        running = [p for p in registry._running.values() if not p.exited and p.gateway_input_owner]
    if not running:
        return []
    physical = physical_target(authority, ref)
    lineage = _compression_lineage(store, physical)
    keys = {live.route, *lineage}
    candidates = [p for p in running if p.session_key in keys and (p.owner_task_id or p.task_id) in lineage]
    # Multiple parallel commands often belong to the same input. No storage I/O
    # under the registry lock, and only one lookup per distinct owner.
    owners = {p.gateway_input_owner for p in candidates}
    discarded = {owner for owner in owners
                 if (row := store.messages.gateway_input_owner_row(physical, owner)) is not None and row >= target_id}
    return [p for p in candidates if p.gateway_input_owner in discarded]


def stop_rewound_processes(processes):
    """Only the first successful commit owns these stops. Never undo the receipt on a stop error."""
    if not processes:
        return
    from terminal_backends.process_registry import process_registry  # health: allow PLC0415 -- no registry on cold reads

    for proc in processes:
        with process_registry._lock:
            if process_registry._running.get(proc.id) is not proc or proc.exited:
                continue
        try:
            result = process_registry.kill_process(proc.id, source="session.rewind", consume_output=True)
            if result.get("status") == "error":
                logger.warning("Rewind could not stop background process %s", proc.id)
        except Exception:  # health: allow BLE001 -- other discarded tasks still need their stops
            logger.warning("Rewind failed to stop background process %s", proc.id, exc_info=True)
