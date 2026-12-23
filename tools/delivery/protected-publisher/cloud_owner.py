"""Cloud existing source-check qualification; no hosted Site publication."""
from pathlib import Path
import re
import runpy
import shlex
import subprocess
import tempfile

REPO = "maldous/aldous-info-platform"
REPO_ID = 1455889950
ISSUE = "UIF-1653"
ISSUE_ID = "38952c5c-6764-445b-b7a6-aa926b5f2074"
PROJECT_ID = "b434235f-cc3f-4077-b031-1ff52d7b63cf"
# Only this ordinary export-confinement source pilot, not the owner-only
# AGENTS/README records or any other project issue.
PATHS = frozenset(("scripts/check-export.py", "scripts/test_check_export.py"))
HERE = Path(__file__).resolve().parent

# This owned fixture checks the specific pilot acceptance independently of the
# candidate's own test file. Everything is synthetic, inside the isolated /tmp.
EXPORT_CONFINEMENT_PROBE = r"""import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

for flags in ([], ["-O"]):
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        for name in ("dist", "docs", "scripts"):
            (root / name).mkdir()
        shutil.copyfile("/work/scripts/check-export.py", root / "scripts/check-export.py")
        (root / "outside.txt").write_bytes(b"synthetic outside data")
        (root / "dist" / "unreferenced.txt").symlink_to("../outside.txt")
        (root / "dist" / "index.html").write_bytes(b"<p>synthetic</p>")
        files = {name: hashlib.sha256((root / path).read_bytes()).hexdigest()
                 for name, path in (("unreferenced.txt", "outside.txt"),
                                    ("index.html", "dist/index.html"))}
        (root / "docs" / "published-assets.sha256.json").write_text(json.dumps(files))
        result = subprocess.run([sys.executable, "-I", *flags, str(root / "scripts/check-export.py")],
                                capture_output=True, timeout=10)
        if result.returncode == 0 or b"PASS:" in result.stdout:
            raise SystemExit("Cloud export did not reject the synthetic outside file")
        # Observe the existing file-read boundary before executing the
        # candidate's entry point; an exception from an attempted unsafe read
        # is not accepted as a successful confinement rejection.
        instrument = (
            "from pathlib import Path; import runpy, sys\n"
            "dist = Path(sys.argv[1]) / 'dist'\n"
            "read_bytes = Path.read_bytes\n"
            "def guarded(path):\n"
            "    if path.is_relative_to(dist) and not path.resolve().is_relative_to(dist):\n"
            "        raise RuntimeError('SYNTHETIC_OUTSIDE_READ')\n"
            "    return read_bytes(path)\n"
            "Path.read_bytes = guarded\n"
            "runpy.run_path(str(dist.parent / 'scripts/check-export.py'), run_name='__main__')\n"
        )
        observed = subprocess.run([sys.executable, "-I", *flags, "-c", instrument, str(root)],
                                  capture_output=True, timeout=10)
        if (observed.returncode == 0 or b"PASS:" in observed.stdout
                or b"SYNTHETIC_OUTSIDE_READ" in observed.stderr):
            raise SystemExit("Cloud export attempted to read synthetic outside bytes")
"""


def require(ok, reason):
    if not ok:
        raise SystemExit(reason)


def check_scope(api, *, timeout=30):
    """Read the incumbent owner; no rule, credential or Site mutation."""
    root = "repos/" + REPO
    viewer = api("user", timeout=timeout)
    repo = api(root, timeout=timeout)
    require(viewer["login"] == "maldous" and repo["full_name"] == REPO
            and repo["id"] == REPO_ID and repo["private"] is False
            and repo["owner"]["login"] == viewer["login"]
            and repo["permissions"]["push"] is True and not repo["delete_branch_on_merge"]
            and repo["allow_merge_commit"] is True,
            "Cloud incumbent source publisher changed")
    rules = api(root + "/rules/branches/develop", timeout=timeout)
    branch = api(root + "/branches/develop", timeout=timeout)
    require(rules == [] and branch["name"] == "develop" and branch["protected"] is False,
            "Cloud existing source protection changed")
    return viewer["id"]


def qualification(git, base, head, *, paths_scope=None,allow_added=False):
    """Use the project's existing checks against exact immutable Git source."""
    require(all(re.fullmatch(r"[a-f0-9]{40}", rev) for rev in (base, head)),
            "Cloud immutable revisions required")
    files = runpy.run_path(str(HERE / "verify-test"))["files"]
    old, new = files(git, base), files(git, head)
    changed = {name for name in old.keys() | new.keys() if old.get(name) != new.get(name)}
    require((changed == PATHS if paths_scope is None else bool(changed) and changed <= frozenset(paths_scope)) and all(name in new and new[name][0]=="100644" and (old[name][0]=="100644" if name in old else allow_added) for name in changed),
            "Cloud approved export-confinement source scope changed")
    git("diff", "--check", base, head)
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp) / "work"
        work.mkdir()
        for name, (mode, oid) in new.items():
            data = git("cat-file", "blob", oid)
            if name in changed:
                require(b"\0" not in data, "Cloud source is not text")
                data.decode("utf-8")
            target = work / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as stream:
                stream.write(data)
            target.chmod(0o755 if mode == "100755" else 0o644)
        isolation = ["/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session",
                     "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin",
                     "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
                     "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
                     "--chdir", "/work", "--clearenv", "--setenv", "PATH", "/usr/bin:/bin",
                     "--setenv", "HOME", "/tmp", "--setenv", "LANG", "C.UTF-8",
                     "--setenv", "GIT_CONFIG_NOSYSTEM", "1", "--setenv", "GIT_CONFIG_GLOBAL", "/dev/null"]
        def isolated(write, command):
            result = subprocess.run([*isolation, "--bind" if write else "--ro-bind",
                       str(work), "/work", "/bin/sh", "-ec", command],
                       env={"PATH": "/usr/bin:/bin"}, stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180)
            require(result.returncode == 0, "Cloud isolated existing source check failed")

        # The existing lint enumerates tracked files using git ls-files. Its
        # disposable index contains only materialized exact regular Git blobs;
        # it provides no publisher credentials, remote or repository history.
        isolated(True, "mkdir /tmp/empty-template; git -c init.templateDir=/tmp/empty-template init -q; "
                       "git -c core.hooksPath=/dev/null add -f -- .; npm run build")
        for name, (_, oid) in new.items():
            path = work / name
            require(not path.is_symlink() and path.is_file()
                    and path.read_bytes() == git("cat-file", "blob", oid),
                    "Cloud build changed reviewed source")
        # Validate the build staging against immutable source, independently of
        # the candidate's own reported result. No new deployment/check target.
        expected = {name.removeprefix("dist/"): oid for name, (_, oid) in new.items()
                    if name.startswith("dist/")}
        staged = work / "build"
        require(staged.is_dir() and not staged.is_symlink(), "Cloud build staging missing")
        entries = list(staged.rglob("*"))
        require(all(not path.is_symlink() and (path.is_file() or path.is_dir()) for path in entries),
                "Cloud staged source has nonregular entries")
        actual = {str(path.relative_to(staged)) for path in entries if path.is_file()}
        require(actual == set(expected), "Cloud staged source inventory differs")
        for name, oid in expected.items():
            path = staged / name
            require(not path.is_symlink() and path.read_bytes() == git("cat-file", "blob", oid),
                    "Cloud staged source differs")
        isolated(False, "npm run lint; npm run test:lint; npm test; "
                        "python3 -I -B scripts/test_check_export.py; "
                        "python3 -I -O -B scripts/test_check_export.py")
        if paths_scope is None or PATHS & changed:
            isolated(False,"python3 -I -B -c " + shlex.quote(EXPORT_CONFINEMENT_PROBE))
    return git("rev-parse", head + "^{tree}").decode().strip()


def destination(api, phase, number, public, base, head, path, digest, *, timeout=30):
    return destination_bound(api,phase,number,public,base,head,path,digest,timeout=timeout,issue=ISSUE,paths_scope=PATHS)

def destination_bound(api, phase, number, public, base, head, path, digest, *, timeout=30, issue, paths_scope,allow_added=False):
    """Reuse current source-only expected-head readback for exact bound issue."""
    module = runpy.run_path(str(HERE / "anqr_owner.py"))
    return module["scoped_destination"](api, phase, number, public, base, head, path, digest,
                  repo=REPO, issue=issue, paths_scope=paths_scope, check_scope=check_scope,
                  timeout=timeout,allow_added=allow_added)
