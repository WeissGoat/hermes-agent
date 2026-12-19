"""Exercise foreground gateway discovery with an existing Dashboard-owned directory."""
import os
import subprocess
import sys
from pathlib import Path

from gateway import host_rendezvous as hr

# The Dashboard starts as a sibling under s6, without the foreground wrapper's exports.
dashboard_env = dict(os.environ, HOME="/opt/data")
dashboard_env.pop("HERMES_GATEWAY_LOCK_DIR", None)
dashboard = subprocess.check_output(
    ["/command/s6-setuidgid", "hermes", sys.executable, "-c", """
from gateway.host_rendezvous import ensure_host_state_dir
print(ensure_host_state_dir())
"""],
    env=dashboard_env, text=True, timeout=30,
)
dashboard_dir = Path(dashboard.strip())
owner = dashboard_dir.stat().st_uid
assert owner != 0 and os.getuid() == 0
assert hr.claim_host_lock(hr.ROLE_GATEWAY)[0] == hr.HostLockOutcome.ACQUIRED
assert hr.publish_record(hr.ROLE_GATEWAY, profiles=("default",), home=os.environ["HERMES_HOME"])
assert hr.read_record(hr.ROLE_GATEWAY) is not None, "gateway rejected its own host record"
assert dashboard_dir.stat().st_uid == owner

# A separate root CLI has its own login HOME and must find the same live owner.
subprocess.run(
    [sys.executable, "-c", """
import os
from gateway import host_rendezvous as hr
from gateway.host_topology import host_gateway_serving

owner = host_gateway_serving("default")
assert owner and owner.source == "host_record" and owner.pid == os.getppid()
assert hr.claim_host_lock(hr.ROLE_GATEWAY)[0] == hr.HostLockOutcome.HELD_BY_OTHER
"""],
    env=dict(dashboard_env, HOME="/root"), check=True, timeout=30,
)
