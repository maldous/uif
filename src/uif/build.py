"""Prepare clean public source and execute only fixed commands without host access."""

from dataclasses import asdict
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

from .engine import Hold, require
from .publisher import Publication
from .worker import safe_path, run_worker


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
        if not sandbox(root, *command):
            return name + " failed"
    return None


def contract(text, changed):
    # Never reduce an external destination to a source-only success.
    if re.search(
        r"\b(deploy\w*|install\w*|running service|restart\w*|activate|live|"
        r"roll ?out|upgrade|provision\w*|release\w*|package\w*|artifact\w*|"
        r"site|upload|rollout|announce|post to|website|publish (?:to|on) (?!github))\b",
        text,
        re.I,
    ):
        return "external"
    if any(p.startswith("src/uif/") for p in changed):
        return "service"
    if any(
        p == "AGENTS.md" or p.startswith(("docs/agents/", ".agents/")) for p in changed
    ):
        return "instructions"
    return "source"


class Build:
    def __init__(self, journal, publisher, provider):
        self.j = journal
        self.pub = publisher
        self.provider = provider

    def __call__(self, op, text):
        resources(self.j.root)
        policy = self.pub.policy
        repo, base = policy.repository, policy.base_branch
        sha = self.pub.base_tip(repo, base)
        router = self.provider(lambda event: self.j.event(op, **event))
        router.probe()
        work = self.j.root / op["op"] / str(op["attempt"])
        work.parent.mkdir(exist_ok=True, mode=0o700)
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
        paths = {f for f in files if safe_path(f)}
        # Honor explicit paths. Inference may narrow implied scope, never
        # expand an explicit list of files to unrelated source.
        named = {
            f
            for f in paths
            if re.search(r"(?<![\w./-])" + re.escape(f) + r"(?![\w/-])", text)
        }
        if named:
            paths = named
        for f in re.findall(
            r"(?<![\w./])[\w./-]+\.(?:py|md|json|toml|txt|rst)\b", text
        ):
            if safe_path(f) and (work / f).parent.is_dir() and not (work / f).exists():
                paths.add(f)
        self.j.event(op, stage="checkout", outcome="clean", base=sha)
        checks = []

        def check():
            resources(work)
            git(work, "add", "-A", "--", ".")
            tree = git(work, "write-tree")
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

        changed = run_worker(router, work, text, sorted(paths), check)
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
        git(work, "commit", "-m", "Implement verified delivery " + op["op"])
        require(git(work, "rev-parse", "HEAD^{tree}") == checks[-1][0])
        target = Publication(
            repo,
            branch,
            base,
            sha,
            git(work, "rev-parse", "HEAD"),
            checks[-1][0],
            op["op"],
        )
        return dict(
            checkout=str(work),
            target=asdict(target),
            reviewer="bounded-tool-review",
            contract=contract(text, changed),
            paths=changed,
        )


def destination(op, text):
    """Only the Git source contract is satisfied by a verified merge alone."""
    expected = contract(text, op["paths"])
    require(op["contract"] == expected)
    if expected != "source":
        raise Hold("separate installation or deployment readback required")
    return dict(
        kind=expected, commit=op["merged"]["merge_sha"], tree=op["merged"]["tree"]
    )
