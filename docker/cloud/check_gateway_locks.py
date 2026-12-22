"""Exercise foreground gateway discovery with an existing Dashboard-owned directory."""
import os
import stat
import subprocess
import sys
from pathlib import Path

from gateway import host_rendezvous as hr

# Dockerfile mounts a disposable tmpfs here. Simulate both old data owners.
home = Path(os.environ["HERMES_HOME"])
if not any(line.split()[1:3] == [str(home), "tmpfs"] for line in Path("/proc/mounts").read_text().splitlines()):
    raise RuntimeError("this build check requires a disposable tmpfs at HERMES_HOME")
marker = home / "home/.hermes/workspace/project"
marker.mkdir(parents=True)
os.chown(marker, 1234, 2345)
for _ in range(2):
    subprocess.run([sys.executable, "-I", "/opt/hermes/docker/cloud/root_home.py", str(home)], check=True)
    assert home.stat().st_uid == 0 and stat.S_IMODE(home.stat().st_mode) == 0o750
    assert (marker.stat().st_uid, marker.stat().st_gid) == (1234, 2345)

from pm.filesystem import durable_write_bytes
from pm.publication import _cloud_config_target

config = home / "config.yaml"
target = _cloud_config_target(config)
assert target == home / ".dashboard/config.yaml"
durable_write_bytes(target, config.read_bytes())
assert config.is_symlink() and target.stat().st_uid == target.parent.stat().st_uid != 0

# The Dashboard starts as a sibling under s6, without the foreground wrapper's exports.
cli_env = dict(os.environ, HOME="/root")
cli_env.pop("HERMES_GATEWAY_LOCK_DIR", None)
dashboard_env = dict(cli_env, HOME=str(home), HERMES_GATEWAY_LOCK_DIR=str(home / ".dashboard/gateway-locks"))
dashboard = subprocess.check_output(
    ["/command/s6-setuidgid", "hermes", sys.executable, "-c", """
from pathlib import Path
from tempfile import TemporaryDirectory
import os
from gateway.host_rendezvous import ensure_host_state_dir
home = Path(os.environ["HERMES_HOME"])
from providers.plugin_reload import _new_root
from hermes_cli.web_server_session_relay import sessions_mode
assert sessions_mode() == "legacy"
assert not os.access(home, os.W_OK)
assert os.access(home / "config.yaml", os.R_OK)
assert _new_root().parent == home / ".dashboard/runtime/provider-plugins"
# The default plugin installer must serialize config changes beside the managed link.
with (home / "config.yaml.lock").open("r+"):
    pass
with TemporaryDirectory(dir=home / "plugins") as plugin:
    (Path(plugin) / "plugin.yaml").write_text("name: offline-test")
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
    env=cli_env, check=True, timeout=30,
)
