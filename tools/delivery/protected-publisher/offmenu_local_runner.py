"""Private, networkless local executor for the fixed OffMenu web checks.

This is intentionally not a general command runner: its only commands are the
incumbent ``offmenu_validation.COMMANDS`` and it never receives a shell string.
"""
import os
from pathlib import Path
import re
import resource
import selectors
import shutil
import stat
import subprocess
import tempfile
import time

from offmenu_validation import COMMANDS, fingerprint, require, sha

MAX_LOG = 1024 * 1024
TIMEOUT = 180
TOOLCHAIN = {"node": "v24.22.3", "npm": "11.19.1"}


TOOL_DIGEST = "4bed4cd90fae2cb2d7720ed343d74be10f6edf2c053a64e5557d51a107efe52e"


def tool_digest(root):
    rows = []
    for path in sorted(root.rglob("*")):
        name = path.relative_to(root).as_posix()
        mode = path.lstat().st_mode
        if stat.S_ISLNK(mode):
            require(path.resolve(strict=True).is_relative_to(root), "external tool link")
            rows.append((name, "link", os.readlink(path)))
        elif stat.S_ISREG(mode):
            rows.append((name, "file", bool(mode & 0o111), sha(path.read_bytes())))
        else:
            require(stat.S_ISDIR(mode), "nonregular tool entry")
            rows.append((name, "directory"))
    return fingerprint(rows)


def check_toolchain(directory, tools):
    require(tools.resolve() == tools and tools.is_dir() and
            tool_digest(tools) == TOOL_DIGEST, "unqualified tool tree")
    versions = {}
    with tempfile.TemporaryDirectory(dir=directory) as empty:
        for name, expected in TOOLCHAIN.items():
            status, output = _run(["/tools/bin/" + name, "--version"], source=empty, tools=tools,
                                  cache=empty, writable=False, timeout=10)
            require(status == 0 and output.strip() == expected.encode(),
                    "unqualified " + name + " version")
            versions[name] = output.strip().decode("ascii")
    return versions


def _private_directory(path, label):
    path = Path(path)
    info = path.lstat()
    require(path.resolve() == path and stat.S_ISDIR(info.st_mode)
            and info.st_uid == os.geteuid() and not info.st_mode & 0o077,
            label + " must be a private owned directory")
    return path


def _regular_tree(root, *, ignore_node_modules=False):
    """Hash an ordinary tree and refuse links/devices before exposing it."""
    root = Path(root)
    entries = []
    for path in sorted(root.rglob("*"), key=lambda item: str(item.relative_to(root))):
        relative = path.relative_to(root)
        if ignore_node_modules and relative.parts[0] == "node_modules":
            continue
        info = path.lstat()
        require(not stat.S_ISLNK(info.st_mode), "links are not permitted in validation source")
        if stat.S_ISDIR(info.st_mode):
            entries.append((str(relative), "dir"))
        else:
            require(stat.S_ISREG(info.st_mode), "nonregular validation source entry")
            entries.append((str(relative), "file", sha(path.read_bytes())))
    return fingerprint(entries)


def _preexec():
    # Inherited by bubblewrap and its child.  CPU affinity is a real two-CPU
    # ceiling where the host exposes at least two allowed CPUs; RLIMIT_CPU
    # provides a second bounded execution limit.
    allowed = sorted(os.sched_getaffinity(0))
    os.sched_setaffinity(0, set(allowed[:2]))
    resource.setrlimit(resource.RLIMIT_CPU, (TIMEOUT, TIMEOUT))


def _run(argv, *, tools, source, cache, writable, timeout=TIMEOUT):
    isolation = [
        "/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session",
        "--ro-bind", str(tools), "/tools",
        "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin",
        "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
        "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
        "--ro-bind", str(source), "/source",
        "--bind" if writable else "--ro-bind", str(cache), "/cache", "--chdir", "/work", "--clearenv",
        "--setenv", "PATH", "/tools/bin:/usr/bin:/bin", "--setenv", "HOME", "/tmp",
        "--setenv", "LANG", "C.UTF-8", "--setenv", "npm_config_cache", "/cache",
        "--setenv", "npm_config_offline", "true", "--setenv", "npm_config_audit", "false",
        "--setenv", "npm_config_fund", "false",
        "--bind" if writable else "--ro-bind", str(source), "/work", "--",
        *argv,
    ]
    started = time.monotonic()
    process = subprocess.Popen(isolation, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, env={"PATH": "/usr/bin:/bin"},
                               preexec_fn=_preexec)
    output = bytearray()
    selector = selectors.DefaultSelector()
    selector.register(process.stdout, selectors.EVENT_READ)
    try:
        while True:
            if time.monotonic() - started > timeout:
                process.kill()
                process.wait()
                raise ValueError("local validation timed out")
            ready = selector.select(timeout=0.1)
            for _key, _events in ready:
                block = os.read(process.stdout.fileno(), 65536)
                if not block:
                    selector.unregister(process.stdout)
                else:
                    output.extend(block)
                    if len(output) > MAX_LOG:
                        process.kill()
                        process.wait()
                        raise ValueError("local validation log limit exceeded")
            if not selector.get_map() and process.poll() is not None:
                break
        return process.returncode, bytes(output)
    finally:
        selector.close()
        process.stdout.close()
        if process.poll() is None:
            process.kill()
            process.wait()


def _test_summary(log):
    text = log.decode("utf-8", "replace")
    values = {field: re.findall(r"^(?:#|ℹ)\s+" + field + r"\s+(\d+)\s*$", text, re.MULTILINE)
              for field in ("tests", "pass", "fail", "cancelled", "skipped", "todo")}
    require(all(len(rows) == 1 for rows in values.values()), "web test terminal summary incomplete")
    summary = {field: int(rows[0]) for field, rows in values.items()}
    require(summary["tests"] > 0 and summary["pass"] == summary["tests"], "web test command ran no passing tests")
    require(all(summary[field] == 0 for field in ("fail", "cancelled", "skipped", "todo")),
            "web test command reported failures, cancellations, skips, or todo")


def run_checks(source: Path, cache: Path, scratch: Path, *, tools: Path):
    """Execute the two fixed commands in an unprivileged, offline namespace."""
    source, cache, scratch = map(Path, (source, cache, scratch))
    source = _private_directory(source, "source")
    cache = _private_directory(cache, "cache")
    scratch = _private_directory(scratch, "scratch")
    require(not any(path.name == ".git" for path in source.rglob(".git")), "source must not contain .git")
    require((cache / "_cacache").is_dir(), "private copied npm cache missing _cacache")
    require(source != cache and source != scratch and cache != scratch
            and not any(left in right.parents for left, right in ((source, cache), (cache, source),
                                                                  (source, scratch), (scratch, source),
                                                                  (cache, scratch), (scratch, cache))),
            "validation paths overlap")
    require(COMMANDS == [["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"], ["npm", "test"]],
            "fixed OffMenu commands changed")
    source_before = _regular_tree(source)
    require((source / "package-lock.json").is_file(), "source package lock missing")
    environment = {"versions": check_toolchain(scratch, tools), "tools": TOOL_DIGEST,
                   "bwrap": sha(Path("/usr/bin/bwrap").read_bytes()),
                   "commands": COMMANDS, "network": "unshare-all", "cpus": 2,
                   "log_limit": MAX_LOG, "timeout": TIMEOUT}
    checks = []
    with tempfile.TemporaryDirectory(prefix="offmenu-local-", dir=scratch) as temporary:
        work = Path(temporary) / "work"
        shutil.copytree(source, work, symlinks=False)
        # npm ci is allowed only in this disposable copy.  It receives a copied
        # cache writable only during install, no host home, and an empty network namespace.
        exit_code, log = _run(COMMANDS[0], tools=tools, source=work, cache=cache, writable=True)
        require(exit_code == 0, "offline npm ci failed")
        require(_regular_tree(work, ignore_node_modules=True) == source_before,
                "dependency install changed source")
        installed = work / "node_modules" / ".package-lock.json"
        require(installed.is_file(), "npm ci installed dependency lock missing")
        checks.append(dict(id="source-0", argv=list(COMMANDS[0]), required=True,
                           status="succeeded", exit_code=0, skipped=False, log_sha256=sha(log)))
        exit_code, log = _run(COMMANDS[1], tools=tools, source=work, cache=cache, writable=False)
        require(exit_code == 0, "offline npm test failed")
        _test_summary(log)
        checks.append(dict(id="source-1", argv=list(COMMANDS[1]), required=True,
                           status="succeeded", exit_code=0, skipped=False, log_sha256=sha(log)))
        dependencies = fingerprint(dict(source_lock=sha((source / "package-lock.json").read_bytes()),
                                        installed_lock=sha(installed.read_bytes())))
    require(_regular_tree(source) == source_before, "source changed during validation")
    require(check_toolchain(scratch, tools) == environment["versions"], "toolchain changed")
    return dict(checks=checks, versions=environment["versions"], environment_sha256=fingerprint(environment), dependencies_sha256=dependencies)
