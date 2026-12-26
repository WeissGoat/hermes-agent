"""Prepare the root gateway's home before s6 starts any profile processes (Linux)."""

from contextlib import closing, contextmanager
import os
from pathlib import Path
import pwd
import re
import sqlite3
import stat
import sys
from tempfile import TemporaryDirectory

from hermes_constants import PROFILE_ID_RE, named_profile_has_servable_identity, named_profile_is_deleted
from hermes_cli.container_boot import _STALE_RUNTIME_FILES
from pm.environments import install_key


def mount_id(fd):
    # st_dev cannot tell a bind of another directory on the same filesystem apart.
    for line in Path(f"/proc/self/fdinfo/{fd}").read_text().splitlines():
        if line.startswith("mnt_id:"):
            return int(line.split()[1])
    raise RuntimeError("cannot verify data mount")


@contextmanager
def checked(path, *, directory=False, mount=None):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    fd = os.open(path, flags | (os.O_DIRECTORY if directory else 0))
    try:
        node = os.fstat(fd)
        if not directory and (not stat.S_ISREG(node.st_mode) or node.st_nlink != 1):
            raise RuntimeError(f"expected a private regular file at {path}")
        if mount is not None and mount_id(fd) != mount:
            raise RuntimeError(f"refusing to change a separate mount at {path}")
        yield fd
    finally:
        os.close(fd)


def own(fd, uid, gid, mode):
    node = os.fstat(fd)
    if (node.st_uid, node.st_gid) != (uid, gid):
        os.fchown(fd, uid, gid)
    if stat.S_IMODE(node.st_mode) != mode:
        os.fchmod(fd, mode)


def prepare(home, *, named=False, parent_volume=None):
    if not home.is_absolute() or home == Path("/") or home.resolve(strict=True) != home:
        raise RuntimeError(f"invalid root gateway home: {home}")
    account = pwd.getpwnam("hermes")
    uid, gid = account.pw_uid, account.pw_gid
    with checked(home, directory=True) as fd:
        volume = mount_id(fd)
        if parent_volume is not None and volume != parent_volume:
            raise RuntimeError(f"refusing to change a separately mounted profile: {home}")
        own(fd, 0, gid, 0o750)

    # The next boot hook runs as hermes and cannot unlink a previous PID
    # namespace's files here. Apply its exact list before any services start.
    for name in _STALE_RUNTIME_FILES:
        stale = home / name
        if os.path.lexists(stale):
            with checked(stale, mount=volume):
                stale.unlink()

    if named and os.path.lexists(home / "profile.yaml"):
        with checked(home / "profile.yaml", mount=volume) as fd:
            own(fd, 0, gid, 0o640)

    def folder(name, *, repair=False, mode=0o750):
        path = home / name
        try:
            path.mkdir(mode=0o700)
        except FileExistsError:
            if not repair:
                return path
        with checked(path, directory=True, mount=volume) as fd:
            own(fd, uid, gid, mode)
        return path

    def shared(path, mode=0o600, *, owner=uid, template=None, initial=None):
        try:
            with path.open("xb") as target:
                if template and template.is_file():
                    target.write(template.read_bytes())
                elif initial is not None:
                    target.write(initial)
        except FileExistsError:
            pass
        with checked(path, mount=volume) as fd:
            own(fd, owner, gid, mode)

    # No traversal of user content, including same-device binds below home/workspace.
    # v1 installs default catalog plugins as the service user before the gateway starts.
    # Provision only missing directories. Keep existing plugin trees and binds untouched.
    for name in ("cron", "sessions", "hooks", "memories", "skills", "skins", "plans", "plugins",
                 "workspace", "home", "pairing", "cache", "audio_cache", "image_cache"):
        folder(name)
    for name in ("logs", "logs/gateways", "backups", "platforms", "platforms/pairing"):
        folder(name, repair=True)
    # Inherit the service group on root's copies, so the Dashboard can compare
    # the newest snapshot before saving another one.
    snapshots = folder("backups/config", repair=True, mode=0o2750)
    for path in snapshots.iterdir():
        if not re.fullmatch(r"config\.yaml\.good\.[0-9]{8}-[0-9]{6}", path.name):
            continue
        with checked(path, mount=volume) as fd:
            if os.fstat(fd).st_uid == 0:
                own(fd, 0, gid, 0o640)

    install = Path(__file__).resolve().parents[2]
    if not named:
        folder("profiles", repair=True)
        state = Path("installs") / install_key(install)
        for name in ("installs", state, state / "locks"):
            folder(name, repair=True)
        shared(home / state / "locks/install.lock", 0o660, owner=0)
        old_lock = home / state / ".install.lock"
        if old_lock.exists():
            shared(old_lock, 0o660, owner=0)

    # Both processes publish settings atomically beside their resolved targets.
    # Only the managed link is accepted. A restart between rename and symlink
    # picks up the existing target without seeding over the operator's settings.
    settings = folder(".dashboard", repair=True, mode=0o700)

    def dashboard_file(name, mode, template=None):
        source, target = home / name, settings / name
        relative = target.relative_to(home)
        if source.is_symlink():
            if os.readlink(source) != str(relative) or not target.is_file():
                raise RuntimeError(f"unexpected link at {source}")
        elif source.exists():
            with checked(source, mount=volume):
                if os.path.lexists(target):
                    raise RuntimeError(f"conflicting files at {source} and {target}")
                source.rename(target)
        shared(target, mode, template=template)
        if not source.is_symlink():
            source.symlink_to(relative)

    dashboard_file("config.yaml", 0o640, None if named else install / "cli-config.yaml.example")
    dashboard_file(".env", 0o600, None if named else install / ".env.example")
    dashboard_file("spawn-ledger.json", 0o600)

    for name in ("config.yaml.lock", ".env.lock", "auth.lock", "spawn-ledger.json.lock",
                 "state.db.fts_rebuild.lock", "state.db.quarantine.lock"):
        shared(home / name)
    # Either process may be first to open a newly created profile. The
    # Dashboard cannot create a missing SOUL.md in a root-owned home.
    if not os.path.lexists(home / "SOUL.md"):
        shared(home / "SOUL.md", 0o640, template=install / "docker/SOUL.md")

    # Atomic credential writes preserve an existing owner. Supply that owner
    # before the first root write, unless stage2 still has a bootstrap to seed.
    auth = home / "auth.json"
    if named or os.path.lexists(auth) or not os.environ.get("HERMES_AUTH_JSON_BOOTSTRAP"):
        shared(auth, initial=b'{"providers":{}}\n')

    # Keep the original DB paths. Only initialize absent stores, away from the
    # live filename. An empty state.db trips Hermes' corruption recovery.
    for name in ("state.db", "shared-state.db"):
        db = home / name
        if not os.path.lexists(db):
            if any(os.path.lexists(home / (name + ext)) for ext in ("-wal", "-shm", "-journal")):
                raise RuntimeError(f"orphan SQLite files beside {db}")
            with TemporaryDirectory(dir=home) as temp:
                new = Path(temp) / name
                with closing(sqlite3.connect(new)) as conn:
                    conn.execute("PRAGMA journal_mode=WAL")
                    conn.execute("PRAGMA user_version=0")
                new.rename(db)
        shared(db)
        # The Dashboard cannot create siblings in the control directory. SQLite
        # initializes empty sidecars itself. Never truncate a crash recovery WAL.
        for suffix in ("-wal", "-shm"):
            shared(home / (name + suffix))
    print(f"[stage2] Root gateway home {home} (0:{gid} 0750), Dashboard uid {uid}")
    return volume


def prepare_gateway_homes(home):
    """Visit live direct children only, before s6 starts any gateway or Dashboard."""
    from hermes_cli.profiles import profile_is_standalone

    volume = prepare(home)
    profiles = home / "profiles"
    for profile in sorted(profiles.iterdir()):
        if (profile.name == "default" or not PROFILE_ID_RE.fullmatch(profile.name)
                or profile.is_symlink() or not profile.is_dir() or named_profile_is_deleted(profile)):
            continue
        with checked(profile, directory=True) as fd:
            if mount_id(fd) != volume:
                print(f"[stage2] Leaving separately mounted profile untouched: {profile}")
                continue
        if not named_profile_has_servable_identity(profile):
            continue

        # Never read a standalone flag through an arbitrary operator link.
        config = profile / "config.yaml"
        if config.is_symlink():
            if config.readlink() != Path(".dashboard/config.yaml"):
                raise RuntimeError(f"unexpected link at {config}")
            with checked(profile / ".dashboard", directory=True, mount=volume):
                config = profile / ".dashboard/config.yaml"
        if os.path.lexists(config):
            with checked(config, mount=volume):
                if profile_is_standalone(profile):
                    continue
        prepare(profile, named=True, parent_volume=volume)


if __name__ == "__main__":
    os.umask(0o077)
    prepare_gateway_homes(Path(sys.argv[1]))
