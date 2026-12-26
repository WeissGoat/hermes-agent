"""Run as root on a local Linux Docker host: python3 check_root_restart.py IMAGE."""

import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import tempfile
import threading
import time
from urllib.request import Request, urlopen


MODEL = "gpt-4o-mini"
WEB = "http://127.0.0.1:9119"
PYTHON = "/opt/hermes/.venv/bin/python"


class LoopbackModel(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"object": "list", "data": [{"id": MODEL, "object": "model"}]}).encode())

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path != "/v1/chat/completions" or body["model"] != MODEL:
            return self.send_error(400)
        reply = {"role": "assistant", "content": self.server.challenge}
        meta = dict(id="chatcmpl-test", model=MODEL, created=int(time.time()))
        self.send_response(200)
        if body.get("stream"):
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for delta, finish in ((reply, None), ({}, "stop")):
                chunk = dict(meta, object="chat.completion.chunk",
                             choices=[dict(index=0, delta=delta, finish_reason=finish)])
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")
        else:
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            result = dict(meta, object="chat.completion", choices=[dict(index=0, message=reply, finish_reason="stop")])
            self.wfile.write(json.dumps(result).encode())


def probe(boot):
    """Inside the disposable container. Exercise the shipped CLI and authenticated HTTP routes."""
    from hermes_cli.gateway_runtime_discovery import DiscoveryError, query_identify
    import yaml

    home = Path("/opt/data")
    deadline = time.monotonic() + 150
    while True:
        try:
            owner = query_identify(home, timeout=2)
            if owner["state"] == "ready":
                with urlopen(WEB + "/", timeout=5) as r:
                    html = r.read().decode()
                break
        except (OSError, DiscoveryError):
            if time.monotonic() >= deadline:
                raise
        assert time.monotonic() < deadline, "gateway or Dashboard did not become ready"
        time.sleep(1)
    assert Path(f"/proc/{owner['pid']}").stat().st_uid == 0
    sock = (home / "gateway.sock").lstat()
    assert stat.S_ISSOCK(sock.st_mode) and sock.st_uid == 0 and stat.S_IMODE(sock.st_mode) == 0o600
    assets = re.findall(r'(?:src|href)="(/assets/[^"]+\.(?:css|js))"', html)
    assert any(path.endswith(".js") for path in assets) and any(path.endswith(".css") for path in assets)
    for path in assets:
        with urlopen(WEB + path, timeout=10) as response:
            assert response.status == 200 and response.read(1)
    # v1 no longer embeds a privileged token in the unauthenticated page.
    token = os.environ["HERMES_DASHBOARD_SESSION_TOKEN"]
    assert token and token not in html

    def api(path, change=None):
        request = Request(WEB + "/api/" + path, method="GET" if change is None else "PUT",
                          headers={"X-Hermes-Session-Token": token, "Content-Type": "application/json", "Origin": WEB},
                          data=json.dumps(change).encode() if change else None)
        with urlopen(request, timeout=20) as response:
            assert response.status == 200
            return json.load(response)

    assert api("status")["gateway_running"]
    # Exercise the real pool write path before reading sessions via the Dashboard.
    from hermes_cli.auth import _auth_store_lock, _load_auth_store, _save_auth_store

    with _auth_store_lock():
        _save_auth_store(_load_auth_store())
    assert identity(home) == (0, 10000, 0o750)
    assert identity(home / "auth.json") == (10000, 10000, 0o600)
    assert api("config")["agent"]["max_turns"] == 250 + boot
    assert api("config", {"config": {"agent": {"max_turns": 251 + boot}}})["ok"]
    assert api("config")["agent"]["max_turns"] == 251 + boot
    saved = yaml.safe_load((home / "config.yaml").read_text())
    assert saved["agent"]["max_turns"] == 251 + boot and saved["model"]["default"] == MODEL
    assert saved["agent"]["prompt_replacements"]["preset"] == "cloud-zh"
    if boot:
        assert f"offline-{boot - 1}" in (home / ".env").read_text()
    api("env", {"key": "OPENAI_API_KEY", "value": f"offline-{boot}"})
    assert f"offline-{boot}" in (home / ".env").read_text()
    print(f"Boot {boot}: root gateway ready, private socket, {len(assets)} web assets, status, config and env OK", flush=True)
    with ThreadingHTTPServer(("127.0.0.1", 18732), LoopbackModel) as provider:
        provider.challenge = secrets.token_hex(16)
        threading.Thread(target=provider.serve_forever, daemon=True).start()
        binary = "/usr/local/bin/hermes" if boot == 0 and Path("/usr/local/bin/hermes").exists() else "hermes"
        result = subprocess.run([binary, "chat", "-q", "Hello", "-Q"], timeout=100, capture_output=True, text=True)
        provider.shutdown()
        assert result.returncode == 0 and provider.challenge in result.stdout, (result.stdout, result.stderr)
        sid = re.search(r"session_id:\s*(\S+)", result.stderr)[1]
    sessions = json.dumps(api("sessions?limit=50"))
    assert sid in sessions, "Dashboard did not list the CLI session"
    previous = Path("/tmp/first-session")
    if boot:
        assert previous.read_text() in sessions, "prior session missing after restart"
    else:
        previous.write_text(sid)
    print(f"Boot {boot}: {binary} chat returned nonce, session history OK", flush=True)


def identity(path):
    s = path.lstat()
    return s.st_uid, s.st_gid, stat.S_IMODE(s.st_mode)


def exercise(image, scratch):
    home = scratch / "data"
    home.mkdir(mode=0o700)
    os.chown(home, 10000, 10000)
    (home / "config.yaml").write_text(
        f"model:\n  default: {MODEL}\n  provider: custom\n  api_mode: chat_completions\n"
        "  base_url: http://127.0.0.1:18732/v1\n  context_length: 128000\nagent:\n  max_turns: 250\n"
    )
    (home / ".env").write_text(
        f"OPENAI_API_KEY=test\nAPI_SERVER_ENABLED=true\nAPI_SERVER_KEY={secrets.token_hex(24)}\n"
    )
    # Reproduce a root-created lock and backup directory left over from an earlier boot.
    key = hashlib.sha256(b"/opt/hermes").hexdigest()[:16]
    lock = home / "installs" / key / "locks/install.lock"
    lock.parent.mkdir(parents=True)
    lock.touch(mode=0o600)
    old_backup = home / "backups/config/config.yaml.good.20200101-000000"
    old_backup.parent.mkdir(parents=True)
    old_backup.write_bytes((home / "config.yaml").read_bytes())
    old_backup.chmod(0o640)
    bundle = scratch / "enabled"
    bundle.mkdir()
    for service in ("dashboard", "main-hermes", "profile-gateways"):
        (bundle / service).touch()
    mounts = ["-v", f"{home}:/opt/data", "-v", f"{bundle}:/etc/s6-overlay/s6-rc.d/user/contents.d:ro"]
    markers = {}
    for i, mount in enumerate(("home/.hermes/workspace/project", "workspace/action", "home/collections")):
        folder = scratch / f"mount{i}"
        folder.mkdir()
        file = folder / "marker"
        file.write_text("untouched")
        for item in (folder, file):
            os.chown(item, 1101 + i, 2201 + i)
            markers[item] = identity(item)
        mode = "ro" if i == 2 else "rw"
        mounts.extend(["-v", f"{folder}:/opt/data/{mount}:{mode}"])
    command = ["docker", "run", "--detach", "--network=none", "--cpus=1.25", "--memory=1500m",
               "-e", "UV_PROJECT_ENVIRONMENT=.venv-hermes",
               *mounts, "-e", "HERMES_DASHBOARD_SESSION_TOKEN", "-e", "HERMES_RUN_AS_ROOT=1", "-e", "HERMES_GATEWAY_NO_SUPERVISE=1",
               "-e", "HERMES_DASHBOARD=1", "-e", "HERMES_DASHBOARD_HOST=127.0.0.1", "--entrypoint", PYTHON,
               image, "/opt/hermes/docker/cloud/compose-entrypoint.py", "cloud-zh", "gateway", "run", "--no-supervise"]
    test_env = dict(os.environ, HERMES_DASHBOARD_SESSION_TOKEN=secrets.token_urlsafe(32))
    container = subprocess.check_output(command, env=test_env, text=True).strip()
    print("Isolated container", container[:12], flush=True)
    try:
        for boot in range(3):
            if boot:
                subprocess.run(["docker", "restart", "-t", "25", container], check=True, stdout=subprocess.DEVNULL)
            subprocess.run(["docker", "exec", "-i", container, PYTHON, "-", "--probe", str(boot)],
                           input=Path(__file__).read_bytes(), check=True, timeout=300)
            processes = subprocess.check_output(["docker", "top", container, "-eo", "uid,pid,args"], text=True)
            assert any(line.split()[0] == "10000" and " dashboard --host" in line for line in processes.splitlines())
            assert identity(home) == (0, 10000, 0o750)
            assert identity(lock) == (0, 10000, 0o660)
            for path, expected in markers.items():
                assert identity(path) == expected and (path.is_dir() or path.read_text() == "untouched"), path
            print(f"Boot {boot}: Dashboard uid, locks and {len(markers)} bind identities OK", flush=True)
        logs = subprocess.check_output(["docker", "logs", container], stderr=subprocess.STDOUT, text=True)
        for error in ("Permission denied", "unsafe_control_", "StoreUnavailable", "schema reconcile of state.db failed",
                      "state.db was empty or damaged", "spawn ledger lock unavailable"):
            failures = [line for line in logs.splitlines() if error in line]
            assert not failures, failures[:3]
    except BaseException:
        subprocess.run(["docker", "logs", "--tail", "40", container])
        raise
    finally:
        subprocess.run(["docker", "rm", "-fv", container], check=True, stdout=subprocess.DEVNULL)


if __name__ == "__main__":
    if sys.argv[1] == "--probe":
        probe(int(sys.argv[2]))
    else:
        with tempfile.TemporaryDirectory(prefix="hermes-restart-") as temp:
            exercise(sys.argv[1], Path(temp))
