"""Read-only acceptance of a running user service after a verified source merge."""

import json
import os
import re
import sqlite3
import subprocess
import sys
import zipfile
from contextlib import closing
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

from .engine import Hold, moment, private, require


def _artifact(path):
    private(path)
    require(path.is_file() and path.stat().st_nlink == 1)
    return sha256(path.read_bytes()).hexdigest()


def _release(link):
    require(link.is_symlink())
    directory = link.resolve(strict=True)
    private(directory)
    manifest = directory / "release.json"
    private(manifest)
    require(manifest.is_file() and manifest.stat().st_size <= 65536)
    meta = json.loads(manifest.read_text())
    require(meta["schema"] == 1 and directory.name == meta["commit"])
    require(all(re.fullmatch("[0-9a-f]{40}", meta[key]) for key in ("commit", "tree")))
    for name in ("uif.pyz", "uif.service"):
        require(_artifact(directory / name) == meta[name])
    # Inspect the package format produced by uif.release.package without running it.
    with zipfile.ZipFile(directory / "uif.pyz") as archive:
        source = {key: meta[key] for key in ("commit", "tree", "schema")}
        require(archive.read("uif/revision.py") == f"SOURCE = {source!r}\n".encode())
        require(len(set(archive.namelist())) == len(archive.namelist()))
        require({"__main__.py", "uif/service.py"} <= set(archive.namelist()))
        require(archive.testzip() is None)
    return directory, meta


def _active_unit(home, release, unit_digest):
    expected = {
        "Id": "uif.service",
        "LoadState": "loaded",
        "ActiveState": "active",
        "SubState": "running",
        "MainPID": str(os.getpid()),
        "NeedDaemonReload": "no",
        "DropInPaths": "",
    }
    fields = ",".join([*expected, "FragmentPath"])
    output = subprocess.check_output(
        ["/usr/bin/systemctl", "--user", "show", "uif.service", "--all", "--property=" + fields],
        text=True,
        timeout=15,
        stderr=subprocess.DEVNULL,
    )
    props = dict(line.split("=", 1) for line in output.splitlines())
    require(all(props.get(k) == v for k, v in expected.items()))
    installed = home / ".config/systemd/user/uif.service"
    fragment = Path(props["FragmentPath"]).resolve(strict=True)
    require(
        fragment == installed.resolve(strict=True) and fragment in (installed, release / "uif.service")
    )
    require(
        fragment.is_file()
        and fragment.stat().st_uid == os.getuid()
        and not fragment.stat().st_mode & 0o022
    )
    require(sha256(fragment.read_bytes()).hexdigest() == unit_digest)


def _healthy(root, owner, release):
    private(root)
    path = root / "state.db"
    private(path)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        (activation,) = db.execute("SELECT generation,last_sync,scans FROM activation")
        generation, last_sync, scans = activation
        require(generation == owner and scans > 0)
        # Only service-level events count. A newer startup or failed poll
        # invalidates the previous successful observation.
        poll = None
        for (raw,) in db.execute("SELECT data FROM events WHERE op IS NULL ORDER BY seq DESC"):
            event = json.loads(raw)
            if event["stage"] == "poll" and poll is None:
                require(
                    event["generation"] == owner
                    and event["outcome"] == "success"
                    and event["source"] == release
                    and event["pid"] == os.getpid()
                )
                poll = moment(event["at"])
            if event["stage"] == "startup":
                require(
                    poll is not None
                    and event["generation"] == owner
                    and event["outcome"] == "running"
                    and event["pid"] == os.getpid()
                    and event["source"] == release
                )
                started = moment(event["at"])
                break
        else:
            raise Hold("service startup not observed")
    now = datetime.now(UTC)
    for observed in (poll, moment(last_sync)):
        require(started <= observed and 0 <= (now - observed).total_seconds() <= 180)


def verify_service(op, running_release: dict, root: Path) -> dict:
    """Return a stable receipt. Recheck volatile evidence on every call."""
    try:
        home = Path.home()
        require(root == home / ".local/state/uif" and op["contract"] == "service")
        installs = home / ".local/lib/uif"
        private(installs)
        current, release = _release(installs / "current")
        require(current == installs / release["commit"] and release == op["rollout"]["desired"])
        require(release == running_release and release["commit"] == op["merged"]["merge_sha"])
        require(release["tree"] == op["target"]["candidate_tree"] == op["merged"]["tree"])
        require(Path(sys.argv[0]).resolve(strict=True) == current / "uif.pyz")
        previous, rollback = _release(installs / "previous")
        require(previous == installs / rollback["commit"] and rollback == op["rollout"]["previous"])
        require(previous != current and rollback["uif.service"] == release["uif.service"])
        _active_unit(home, current, release["uif.service"])
        _healthy(root, op["owner"], release)
        require((installs / "current").resolve(strict=True) == current)
        require((installs / "previous").resolve(strict=True) == previous)
        return {
            "kind": "service",
            "commit": release["commit"],
            "tree": release["tree"],
            "artifact": release["uif.pyz"],
            "destination": "uif.service",
        }
    except (
        OSError,
        LookupError,
        ValueError,
        TypeError,
        RuntimeError,
        sqlite3.Error,
        subprocess.SubprocessError,
        zipfile.BadZipFile,
    ):
        raise Hold("service destination or rollback not verified") from None
