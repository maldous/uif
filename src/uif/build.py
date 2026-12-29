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
from .worker import safe_path, run_worker, require_authority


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


# Scope must be fixed before asking an untrusted worker to select any files.
# Repository metadata is checked separately against the enrolled repository.
def _named_paths(text):
    text = re.sub(r"(?i)(?<![\w./-])maldous/uif(?![\w./-])", "UIF", text)
    text = re.sub(
        r"(?i)\brepository:\s*[\w.-]+/[\w.-]+|https?://github\.com/[\w.-]+/[\w.-]+(?=\s|$)",
        "",
        text,
    )
    text = text.replace("**", "")
    require(
        not re.search(
            r"(?i)\b(?:as (?:an? )?(?:example|reference|guide)|for (?:reference|context)|"
            r"reference(?:d)? (?:only|files?)|read[ -]only|refer to|consult|based on)\b",
            text,
        )
        or not re.search(r"[\w/-]+\.\w+", text)
    )
    named = set()
    for token in re.findall(r"""[^\s,;:"'`()<>\[\]]+""", text):
        token = token.rstrip(".!?")
        if token == "README":
            named.add("README.md")
            continue
        if not (
            "/" in token
            or "\\" in token
            or token in {"Makefile", "Dockerfile", "LICENSE", "CHANGELOG"}
            or re.search(r"\.[a-zA-Z][\w-]*$", token)
        ):
            continue
        if token in {"and/or", "I/O", "CI/CD", "e.g", "i.e", "n/a", "N/A"}:
            continue
        require(safe_path(token))
        named.add(token)
    require(
        not re.search(
            r"(?i)\b(?:except|excluding|do not touch|but not|other than)\s+[`*]*[\w./-]+\.\w+",
            text,
        )
    )
    require(
        named
        or not re.search(
            r"(?im)^\s*(?:requested (?:tracked )?|allowed |target )?(?:files?|paths?)\s*:",
            text,
        )
    )
    return named


def _scope(work, files, text):
    named = _named_paths(text)
    if not named:
        return {f for f in files if safe_path(f)}
    for path in named - set(files):
        require((work / path).parent.is_dir() and not (work / path).exists())
        require(re.search(r"\b(?:create|add|new|introduce|write)\b", text, re.I))
    return named


_DENIED = re.compile(
    r"\b(?:on hold|hold off|paused?|defer(?:red)?|embargo|blocked until|"
    r"(?:once|after|when|until|unless|if|pending|subject to|before|awaiting)\b.{0,90}"
    r"\b(?:approv\w*|confirm\w*|authori[sz]\w*|consent|permission|sign[ -]?off|go[ -]?ahead)|"
    r"(?:draft|prepare|write|make|propose|outline) (?:a |an |the )?(?:plan|proposal)\b|"
    r"without (?:making (?:any )?(?:changes?|edits?)|modifying|changing|implementing|editing)|"
    r"not (?:yet )?(?:authori[sz]ed|approved|permitted|ready) (?:to|for)|"
    r"(?:implementation|execution|coding|delivery) (?:authority|permission):? (?:none|no|denied|withheld)|"
    r"wait (?:for|until)|pending approval|awaiting (?:approval|permission)|"
    r"(?:do not|don't|must not|never) (?:yet )?(?:start|proceed|implement|execute|"
    r"change|edit|modify|publish|push|merge|commit|ship|write|work on|"
    r"make (?:any )?(?:changes|edits)|take (?:any )?action)|"
    r"(?:no|without) (?:push(?:es|ing)?|pr[s]?|pull requests?|merg(?:e|es|ing)|publication|commits?|publishing)|"
    r"(?:local|offline|draft|proposal|advisory|evaluation)[ -]only|"
    r"no (?:implementation|automation|coding|changes?|edits?|writes?|code changes?|permission|authority)|"
    r"(?:implementation|execution|changes?|edits?|publication) (?:is |are )?(?:not (?:permitted|authori[sz]ed|approved)|forbidden)|"
    r"(?:analysis|planning|plan|triage|discussion|report|research|investigation|review|read)[ -]only|"
    r"only (?:analyse|analyze|investigate|discuss|review|plan|report))\b|"
    r"^(?:please )?(?:hold|stop|holds?: (?!none\b))\b|\b(?:hold|stop) (?:this|all|work|implementation|delivery|until)\b",
    re.I | re.M,
)
_EXTERNAL = re.compile(
    r"\b(?:deploy|install|restart|activate|go live|roll ?out|upgrade|provision|"
    r"upload|announce|post to|publish (?:to|on) (?!github\b)|"
    r"release (?:a |the |this |to |on |v?\d)|running service|live site|website|"
    r"(?:installation|deployment|activation|rollout) (?:on|in|at|of|to|required|target|must)|"
    r"(?:required?|requires|verify|verified|confirm) (?:the )?(?:installation|deployment|activation|rollout)|"
    r"(?:installed|running|deployed) (?:to|at|in|on)|publish (?:a |the )?(?:package|release|site|artifact)|"
    r"(?:and|then|please|also) (?:send|e-?mail|notify|message|post)|"
    r"send (?:a |an |the )?(?:e-?mail|message|report|notification)|"
    r"(?:via|by|over|to|through|on|in|into) (?:e-?mail|slack|teams|discord|telegram)|"
    r"notify (?:the |our )?(?:team|owner|customer|users?|me)|"
    r"e-?mail (?:the|a|an|this|it|me|us|our|to|results?|summary|report))\b|"
    r"\S+@\S+\.\w+|^(?:please )?e-?mail\b|"
    r"^(?:deployment|delivery|publication)? ?destination:\s*(?!github\b|source\b|repository\b|develop\b)\S",
    re.I | re.M,
)


def request_hold(text):
    """Screen explicit stops, unavailable destinations and unsafe path declarations."""
    normalized = re.sub(
        r"[ \t]+", " ", text.replace("’", "'").replace("**", "").replace("`", "")
    )
    normalized = re.sub(r"(?im)^\s*holds?:\s*(?:none|no|n/a)\.?\s*$", "", normalized)
    normalized = re.sub(
        r"(?i)\b(?:do not (?:edit|modify|change|touch)|no (?:changes|edits) (?:to|outside)) "
        r"(?:any )?(?:other files|anything else|other paths)\b",
        "",
        normalized,
    )
    normalized = re.sub(r"(?m)^\s*(?:[-#>*]+ +)?", "", normalized)
    flattened = " ".join(normalized.split())
    if (
        _DENIED.search(normalized)
        or _DENIED.search(flattened)
        or _EXTERNAL.search(normalized)
        or _EXTERNAL.search(flattened)
    ):
        return True
    try:
        _named_paths(text)
    except Hold:
        return True
    return False


def contract(text, changed):
    # Never reduce an external destination to a source-only success.
    if _EXTERNAL.search(text):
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
        require(not request_hold(text))
        resources(self.j.root)
        policy = self.pub.policy
        repo, base = policy.repository, policy.base_branch
        sha = self.pub.base_tip(repo, base)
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
        paths = _scope(work, files, text)
        require(paths)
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
