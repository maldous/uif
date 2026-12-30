"""Prepare clean public source and execute only fixed commands without host access."""

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import asdict
from pathlib import Path
from urllib.parse import quote

from .capacity import sandboxes
from .engine import Hold, digest, private, require
from .publisher import Publication
from .scope import (
    _clauses,
    _named_paths,
    _scope,
    contract,
    production_scope_requested,
    request_hold,
)
from .worker import require_authority, run_worker, safe_path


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


_HARNESS_PATH = re.compile(
    r"(?:tests|checks|tools|scripts)/(?:[a-zA-Z0-9_][\w.-]*/)*[a-zA-Z0-9_][\w.-]*",
    re.ASCII,
)
_PYTHON_CHECK = re.compile(r"(?:check|lint|verify)(?:[_.-][\w.-]+)?\.py", re.ASCII)
_HARNESS_INPUTS = frozenset(
    {
        "conftest.py", "pyproject.toml", "setup.cfg", "setup.py", "pytest.ini",
        "tox.ini", "uv.lock", "Pipfile", "Pipfile.lock", "requirements.txt",
        "requirements-dev.txt", "constraints.txt", "package.json", "package-lock.json",
        "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml", "tsconfig.json", "jsconfig.json",
        "Cargo.toml", "Cargo.lock", "go.mod", "go.sum", "go.work", "build.rs",
    }
)
_ROUTE_TOOLS = {"python3": "/usr/bin/python3", "node": "/usr/bin/node"}
# Node can count a file containing no tests as a passing wrapper. Use the
# file-specific runner summary. Never parse an untrusted test's stdout.
_NODE_REPORTER = "--test-reporter=data:text/javascript," + quote("""
export default async function* (source) {
    let passed = false;
    for await (const {type, data} of source) {
        if (type === 'test:summary' && typeof data?.file === 'string' && data.file.length > 0 &&
            data.success === true && Number.isSafeInteger(data.counts?.passed) &&
            data.counts.passed > 0) passed = true;
    }
    if (!passed) process.exitCode = 1;
}
""", safe="")


def validate_qualification(value):
    """Validate a private source route's fixed argv, with no shell or free-form code."""
    if not isinstance(value, list) or not 1 <= len(value) <= 8:
        raise ValueError("invalid route qualification")
    commands = []
    for argv in value:
        if not isinstance(argv, list) or not 2 <= len(argv) <= 3 or not all(
            isinstance(arg, str) for arg in argv
        ):
            raise ValueError("invalid route qualification command")
        path = argv[-1]
        python = argv[:-1] == ["python3"] and _PYTHON_CHECK.fullmatch(
            path.rsplit("/", 1)[-1]
        )
        node = argv[:-1] == ["node", "--test"] and path.endswith(".test.mjs")
        if (
            not (python or node)
            or len(path) > 240
            or not _HARNESS_PATH.fullmatch(path)
            or argv in commands
        ):
            raise ValueError("unsupported route qualification command")
        commands.append(argv.copy())
    return commands


def validate_paths(value):
    """Validate exact files or directory prefixes admitted by the existing worker."""
    if not isinstance(value, list) or not 1 <= len(value) <= 128:
        raise ValueError("invalid route paths")
    paths = []
    for path in value:
        if (
            not isinstance(path, str)
            or not safe_path(path + "check.py" if path.endswith("/") else path, routed=True)
            or path in paths
        ):
            raise ValueError("invalid route path")
        paths.append(path)
    return paths


def _harness(qualification):
    return {command[-1].split("/", 1)[0] for command in qualification}


def check_inputs(work, qualification):
    """Bind the protected check roots and build manifests independently of product edits."""
    roots = _harness(qualification)
    entries = git(work, "ls-tree", "-rz", "--full-tree", "HEAD").rstrip("\0").split("\0")
    def selected(row):
        name = row.split("\t", 1)[1]
        return name.split("/", 1)[0] in roots or name.rsplit("/", 1)[-1] in _HARNESS_INPUTS
    return digest([row for row in entries if selected(row)])


def route_path(path, paths, qualification):
    return (
        safe_path(path, routed=True)
        and contract("", [path]) == "source"
        and path.rsplit("/", 1)[-1] not in _HARNESS_INPUTS
        and path.split("/", 1)[0] not in _harness(qualification)
        and any(path.startswith(entry) if entry.endswith("/") else path == entry for entry in paths)
    )


def require_source(text, repo, paths, qualification):
    named, _ = _named_paths(_clauses(text, path_lists=True), repo, routed=True)
    require(contract(text, named, repository=repo) == "source"
            and not production_scope_requested(text)
            and all(route_path(path, paths, qualification) for path in named))


class ReviewExhausted(Hold):
    """The current base and task exhausted the bounded review budget."""


class ReviewCheckpoint:
    """Private evidence for one operation and one exact review input."""

    def __init__(self, directory, op, repository, base, text, *, route=None):
        private(directory)
        binding = [
            op["op"], op.get("owner"), op.get("scope"), repository, base, text,
            op.get("prior"),
        ]
        if route is not None:
            binding.append(route)
        self.binding = digest(binding)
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
    def __init__(self, journal, publisher, provider, *, qualification=None, paths=None, inputs=None):
        self.j = journal
        self.pub = publisher
        self.provider = provider
        if any(v is not None for v in (qualification, paths, inputs)):
            if not isinstance(inputs, str) or not re.fullmatch("[0-9a-f]{64}", inputs):
                raise ValueError("missing route check inputs")
            if qualification is None or paths is None:
                raise ValueError("route qualification and paths must be supplied together")
        self.qualification = (
            tuple(map(tuple, validate_qualification(qualification)))
            if qualification is not None
            else None
        )
        self.paths = tuple(validate_paths(paths)) if paths is not None else None
        self.inputs = inputs
        self.route = [self.qualification, self.paths, inputs] if inputs is not None else None
        self.profile = digest(self.route) if self.route is not None else None

    def _route_path(self, path):
        return route_path(path, self.paths, self.qualification)

    def _route_scope(self, text, repo):
        require_source(text, repo, self.paths, self.qualification)

    def _qualify_route(self, work, op, tree):
        for index, argv in enumerate(self.qualification, start=1):
            require_authority()
            if argv[0] == "python3":
                # Exclude PYTHONPATH and site startup, retaining the reviewed
                # check directory so its tracked helper imports can resolve.
                command = (_ROUTE_TOOLS["python3"], "-E", "-S", "-B", argv[-1])
            else:
                command = (_ROUTE_TOOLS["node"], "--test", _NODE_REPORTER, "--", argv[-1])
            passed = sandbox(work, *command)
            self.j.event(
                op, stage="route_check", tree=tree, profile=self.profile,
                check=index, outcome="verified" if passed else "RouteCheckFailed",
            )
            if not passed:
                return f"route check {index} failed"
        return None

    def cleared_review(self, op, text):
        directory = self.j.root / op["op"]
        if not directory.exists() and not directory.is_symlink():
            return False
        private(directory)
        if not any(directory.glob("review-*.json")):
            return False
        policy = self.pub.policy
        if self.route is not None:
            self._route_scope(text, policy.repository)
        sha = self.pub.base_tip(policy.repository, policy.base_branch)
        saved = ReviewCheckpoint(
            directory, op, policy.repository, sha, text, route=self.route,
        ).restore()
        return saved is not None and saved["stage"] == "clear"

    def __call__(self, op, text):
        policy = self.pub.policy
        repo, base = policy.repository, policy.base_branch
        require(not request_hold(text, repository=repo, routed=self.route is not None))
        if self.route is not None:
            self._route_scope(text, repo)
            require(all(
                os.access(_ROUTE_TOOLS[argv[0]], os.X_OK) for argv in self.qualification
            ))
        resources(self.j.root)
        sha = self.pub.base_tip(repo, base)
        work = self.j.root / op["op"] / str(op["attempt"])
        work.parent.mkdir(exist_ok=True, mode=0o700)
        private(work.parent)
        checkpoint = ReviewCheckpoint(work.parent, op, repo, sha, text, route=self.route)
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
        paths = _scope(work, files, text, repository=repo, routed=self.route is not None)
        if self.route is not None:
            require(check_inputs(work, self.qualification) == self.inputs)
            require(all(
                argv[-1] in files and (work / argv[-1]).stat().st_size > 0
                for argv in self.qualification
            ))
            paths = {path for path in paths if self._route_path(path)}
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
            if self.route is None:
                error = qualify(work)
            else:
                staged = git(work, "diff", "--cached", "--name-only", "--no-renames", "-z")
                changed = set(staged.rstrip("\0").split("\0"))
                require(changed <= paths)
                error = (
                    self._qualify_route(work, op, tree)
                    if contract(text, changed, repository=repo) == "source"
                    else "required source paths were not changed"
                )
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
            routed=self.route is not None,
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
        acceptance = contract(text, changed, repository=repo)
        if self.route is not None:
            require(acceptance == "source" and all(map(self._route_path, changed)))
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
        result = {
            "checkout": str(work),
            "target": asdict(target),
            "reviewer": "bounded-tool-review",
            "contract": acceptance,
            "paths": changed,
        }
        if self.route is not None:
            result["qualification"] = {"tree": target.candidate_tree, "profile": self.profile}
        return result


def destination(op, text):
    """Only the Git source contract is satisfied by a verified merge alone."""
    expected = contract(text, op["paths"], repository=op.get("target", {}).get("repository"))
    require(op["contract"] == expected)
    if expected != "source":
        raise Hold("separate installation or deployment readback required")
    return dict(
        kind=expected, commit=op["merged"]["merge_sha"], tree=op["merged"]["tree"]
    )
