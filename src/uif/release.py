"""Build an immutable, reproducible release from a clean, selected Git commit."""

from hashlib import sha256
import json
import os
import subprocess
import sys
import zipfile


def package(root, destination, revision):
    def git(*args):
        return subprocess.check_output(
            [
                "/usr/bin/git",
                "--no-optional-locks",
                "-c",
                "core.fsmonitor=false",
                *args,
            ],
            cwd=root,
            timeout=60,
            env={
                "PATH": "/usr/bin:/bin",
                "GIT_CONFIG_GLOBAL": "/dev/null",
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_NO_REPLACE_OBJECTS": "1",
            },
        )

    if sys.version_info[:2] != (3, 12) or root.stat().st_uid != os.getuid():
        raise ValueError("checkout owner and Python version required")
    if git("rev-parse", "HEAD").decode().strip() != revision or git(
        "status", "--porcelain"
    ):
        raise ValueError("expected a clean checkout at the selected full revision")
    tree = git("rev-parse", revision + "^{tree}").decode().strip()
    release = destination / revision
    release.mkdir(mode=0o700, parents=True, exist_ok=False)
    paths = (
        git("ls-tree", "-r", "--name-only", revision, "src/uif").decode().splitlines()
    )
    meta = {"commit": revision, "tree": tree, "schema": 1}
    app = release / "uif.pyz"
    with zipfile.ZipFile(app, "x") as z:

        def put(name, content):
            z.writestr(zipfile.ZipInfo(name), content)

        put("__main__.py", "from uif.service import main\nmain()\n")
        put("uif/revision.py", "SOURCE = " + repr(meta) + "\n")
        for name in sorted(paths):
            if name.endswith(".py"):
                put(name.removeprefix("src/"), git("show", revision + ":" + name))
    unit = release / "uif.service"
    unit.write_bytes(git("show", revision + ":systemd/uif.service"))
    for path in (app, unit):
        meta[path.name] = sha256(path.read_bytes()).hexdigest()
        path.chmod(0o400)
    (release / "release.json").write_text(json.dumps(meta, sort_keys=True) + "\n")
    return meta
