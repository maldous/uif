"""Prepare clean public source and execute only fixed commands without host access."""

from dataclasses import asdict
import json
import os
import tempfile
from pathlib import Path
import re
import shutil
import subprocess
import time

from .capacity import sandboxes
from .engine import Hold, digest, private, require
from .publisher import Publication
from .worker import run_worker, require_authority
from .scope import _scope, contract, request_hold


def resources(root, memory=None):
    require(shutil.disk_usage(root).free >= 4 * 1024**3)
    require(os.statvfs(root).f_favail >= 50000)
    if memory is None:
        memory = int(
            re.search(
                r"^MemAvailable:\s+(\d+)", Path("/proc/meminfo").read_text(), re.M
            )[1]
        )
    require(memory >= 2 * 1024**2)


def git(root, *args):
    require_authority()
    env = dict(
        PATH="/usr/bin:/bin",
        LANG="C.UTF-8",
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL="/dev/null",
        GIT_TERMINAL_PROMPT="0",
        HOME="/nonexistent",
    )
    return subprocess.run(
        [
            "/usr/bin/git",
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "http.followRedirects=false",
            "-c",
            "init.templateDir=",
            "-c",
            "user.name=UIF delivery",
            "-c",
            "user.email=uif@localhost",
            *args,
        ],
        env=env,
        stdin=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        check=True,
        timeout=120,
        cwd=root,
        text=True,
    ).stdout.rstrip("\n")


def sandbox(root, *command):
    with sandboxes.admit(require_authority):
        return _sandbox(root, *command)


def _sandbox(root, *command):
    # The .git directory here is a disposable anonymous HTTPS clone. There is
    # no service home, credential mount, writable checkout or host network.
    args = [
        "/usr/bin/bwrap",
        "--die-with-parent",
        "--new-session",
        "--unshare-all",
        "--cap-drop",
        "ALL",
        "--ro-bind",
        "/usr",
        "/usr",
        "--symlink",
        "usr/bin",
        "/bin",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--size",
        "536870912",
        "--tmpfs",
        "/tmp",
        "--dir",
        "/tmp/home",
        "--ro-bind",
        str(root),
        "/source",
        "--chdir",
        "/source",
        *command,
    ]
    env = dict(
        PATH="/usr/bin:/bin",
        HOME="/tmp/home",
        LANG="C.UTF-8",
        PYTHONPATH="src",
        PYTHONDONTWRITEBYTECODE="1",
        GIT_OPTIONAL_LOCKS="0",
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL="/dev/null",
        GIT_TERMINAL_PROMPT="0",
    )
    return (
        subprocess.run(
            args,
            cwd="/",
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=env,
            timeout=180,
        ).returncode
        == 0
    )


def qualify(root):
    for name, command in (
        (
            "compile",
            [
                "python3",
                "-X",
                "pycache_prefix=/tmp/cache",
                "-m",
                "compileall",
                "-q",
                "-f",
                "src",
                "tests",
                "tools",
            ],
        ),
        ("bindings", ["python3", "tools/check_bindings.py"]),
        ("documentation", ["bash", "tools/agents/docs/check.sh", "."]),
        ("tests", ["python3", "-m", "unittest", "discover", "-s", "tests"]),
    ):
        require_authority()
        if not sandbox(root, *command):
            return name + " failed"
    return None


class ReviewExhausted(Hold):
    """The current base and task exhausted the bounded review budget."""


class ReviewCheckpoint:
    """Private evidence for one operation and one exact review input."""

    def __init__(self, directory, op, repository, base, text):
        private(directory)
        self.binding = digest(
            [
                op["op"],
                op.get("owner"),
                op.get("scope"),
                repository,
                base,
                text,
                op.get("prior"),
            ]
        )
        self.path = directory / ("review-" + self.binding + ".json")
        self.tree = None

    def restore(self):
        if not self.path.exists() and not self.path.is_symlink():
            return None
        private(self.path)
        stat = self.path.stat()
        require(
            self.path.is_file()
            and stat.st_nlink == 1
            and 0 < stat.st_size < 12 * 1024**2
        )
        data = json.loads(self.path.read_text())
        require(data.pop("digest") == digest(data) and data["binding"] == self.binding)
        require(re.fullmatch("[a-f0-9]{40}", data["tree"]))
        self.tree = data["tree"]
        return data["state"]

    def save(self, state, tree):
        require_authority()
        data = dict(binding=self.binding, tree=tree, state=state)
        data["digest"] = digest(data)
        with tempfile.TemporaryDirectory(dir=self.path.parent) as tmp:
            next_file = Path(tmp) / "checkpoint"
            with next_file.open("x") as out:
                os.fchmod(out.fileno(), 0o600)
                json.dump(data, out, ensure_ascii=False)
                out.flush()
                os.fsync(out.fileno())
            os.replace(next_file, self.path)
            fd = os.open(self.path.parent, os.O_DIRECTORY | os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)


class Build:
    def __init__(self, journal, publisher, provider):
        self.j = journal
        self.pub = publisher
        self.provider = provider

    def cleared_review(self, op, text):
        directory = self.j.root / op["op"]
        if not directory.exists() and not directory.is_symlink():
            return False
        private(directory)
        if not any(directory.glob("review-*.json")):
            return False
        policy = self.pub.policy
        sha = self.pub.base_tip(policy.repository, policy.base_branch)
        saved = ReviewCheckpoint(directory, op, policy.repository, sha, text).restore()
        return saved is not None and saved["stage"] == "clear"

    def __call__(self, op, text):
        policy = self.pub.policy
        repo, base = policy.repository, policy.base_branch
        require(not request_hold(text, repository=repo))
        resources(self.j.root)
        sha = self.pub.base_tip(repo, base)
        work = self.j.root / op["op"] / str(op["attempt"])
        work.parent.mkdir(exist_ok=True, mode=0o700)
        private(work.parent)
        checkpoint = ReviewCheckpoint(work.parent, op, repo, sha, text)
        saved = checkpoint.restore()
        if saved and saved["stage"] == "correct" and saved["attempt"] >= 3:
            raise ReviewExhausted("Open findings at the correction limit")
        needs_inference = not saved or saved["stage"] != "clear"
        if needs_inference:
            self.j.require_inference_clear(op)
        work.mkdir(mode=0o700)
        branch = "feature/delivery-" + op["op"]
        git(
            work,
            "clone",
            "--quiet",
            "--no-tags",
            "--single-branch",
            "--branch",
            base,
            "--",
            "https://github.com/" + repo + ".git",
            ".",
        )
        require(
            git(work, "rev-parse", "HEAD") == sha
            and not git(work, "status", "--porcelain")
        )
        require(not (work / ".git/objects/info/alternates").exists())
        git(work, "switch", "-c", branch)
        files = git(work, "ls-files", "-z").strip("\0").split("\0")
        require(
            all(not (work / f).is_symlink() and (work / f).is_file() for f in files)
        )
        paths = _scope(work, files, text, repository=repo)
        require(paths)
        router = None
        if needs_inference:
            router = self.provider(lambda event: self.j.event(op, **event))
            require_authority()
            router.probe()
            require_authority()
        self.j.event(op, stage="checkout", outcome="clean", base=sha)
        checks = []

        def check():
            resources(work)
            git(work, "add", "-A", "--", ".")
            tree = git(work, "write-tree")
            if saved is not None and not checks:
                require(tree == checkpoint.tree)
            start = time.monotonic()
            error = qualify(work)
            checks.append((tree, error))
            self.j.event(
                op,
                stage="qualification",
                tree=tree,
                outcome=error or "passed",
                seconds=round(time.monotonic() - start, 2),
            )
            return error

        def record(state):
            require(checks and checks[-1][1] is None)
            checkpoint.save(state, checks[-1][0])
            self.j.event(
                op,
                stage="review_checkpoint",
                tree=checks[-1][0],
                outcome=state["stage"],
            )

        changed = run_worker(
            router,
            work,
            text,
            sorted(paths),
            check,
            operation=op["op"],
            checkpoint=record,
            restore=saved,
        )
        # A model answer alone is never a check result.
        require(changed and set(changed) <= paths and checks and checks[-1][1] is None)
        require(
            bool(git(work, "status", "--porcelain", "--untracked-files=all").strip())
        )
        require(
            not git(work, "diff", "--name-only")
            and not git(work, "ls-files", "--others")
        )
        staged = git(work, "diff", "--cached", "--name-only", "--no-renames", "-z")
        require(sorted(staged.rstrip("\0").split("\0")) == sorted(changed))
        require(git(work, "write-tree") == checks[-1][0])
        git(work, "diff", "--cached", "--check")
        message = "Implement verified delivery " + op["op"]
        previous = None
        if op.get("prior"):
            prior = Publication(**op["prior"])
            require(prior.repository == repo and prior.base_branch == base)
            require(prior.operation_id == op["op"] and prior.branch == branch)
            previous = prior.candidate_sha
            git(work, "fetch", "--no-tags", "origin", "refs/heads/" + branch)
            require(git(work, "rev-parse", "FETCH_HEAD") == previous)
            # Use the reviewed tree on the new base. Preserve published ancestry
            # as the second parent without applying an unreviewed merge result.
            revision = git(
                work,
                "commit-tree",
                checks[-1][0],
                "-p",
                sha,
                "-p",
                previous,
                "-m",
                message,
            )
            git(work, "update-ref", "HEAD", revision, sha)
            require(
                git(work, "show", "-s", "--format=%P", "HEAD") == f"{sha} {previous}"
            )
        else:
            git(work, "commit", "-m", message)
        require(git(work, "rev-parse", "HEAD^{tree}") == checks[-1][0])
        target = Publication(
            repo,
            branch,
            base,
            sha,
            git(work, "rev-parse", "HEAD"),
            checks[-1][0],
            op["op"],
            previous_sha=previous,
        )
        return dict(
            checkout=str(work),
            target=asdict(target),
            reviewer="bounded-tool-review",
            contract=contract(text, changed, repository=repo),
            paths=changed,
        )


def destination(op, text):
    """Only the Git source contract is satisfied by a verified merge alone."""
    expected = contract(text, op["paths"], repository=op.get("target", {}).get("repository"))
    require(op["contract"] == expected)
    if expected != "source":
        raise Hold("separate installation or deployment readback required")
    return dict(
        kind=expected, commit=op["merged"]["merge_sha"], tree=op["merged"]["tree"]
    )
