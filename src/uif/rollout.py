"""Release only an accepted, reviewed tree in a pre-authorized installation."""

from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile

from .build import contract, destination, git, resources, sandbox
from .deployment import verify_service
from .engine import require, private
from .release import package


def replace_link(root, name, revision):
    link = root / name
    require(not link.exists() or link.is_symlink())
    with tempfile.TemporaryDirectory(dir=root) as scratch:
        pointer = Path(scratch) / name
        pointer.symlink_to(revision)
        os.replace(pointer, link)
    fd = os.open(root, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    require(link.resolve(strict=True) == root / revision)


class Rollout:
    def __init__(self, journal, running, publisher, enabled):
        self.j = journal
        self.source = running
        self.pub = publisher
        self.enabled = enabled

    def __call__(self, op, text):
        requested = contract(text, op["paths"])
        require(requested == op["contract"])
        if requested != "service":
            return destination(op, text)
        require(self.enabled is True)
        revision = op["merged"]["merge_sha"]
        if self.source["commit"] == revision:
            return verify_service(op, self.source, self.j.root)
        require(op["stage"] == "destination" and not op.get("proof"))
        root = Path.home() / ".local/lib/uif"
        private(root)
        current = root / "current"
        require(current.is_symlink())
        original = root / self.source["commit"]
        require(current.resolve(strict=True) == original)
        for name in ("uif.pyz", "uif.service"):
            require(
                sha256((original / name).read_bytes()).hexdigest() == self.source[name]
            )
        target = op["target"]
        require(op["checks"]["candidate_sha"] == target["candidate_sha"])
        require(op["checks"]["base_sha"] == target["base_sha"])
        require(len(op["checks"]["checks"]) >= 2)
        require(
            self.pub.base_tip(target["repository"], target["base_branch"]) == revision
        )
        resources(root)
        # Never execute the checkout's packager. Use this trusted release's
        # formatter, read only committed blobs and smoke-test without secrets.
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            tmp = Path(tmp)
            checkout = tmp / "accepted"
            git(
                tmp,
                "clone",
                "--no-tags",
                "--single-branch",
                "--branch",
                target["base_branch"],
                "--",
                "https://github.com/" + target["repository"] + ".git",
                str(checkout),
            )
            require(
                git(checkout, "rev-parse", "HEAD^{tree}") == target["candidate_tree"]
            )
            artifact = package(checkout, tmp, revision)
            require(artifact["uif.service"] == self.source["uif.service"])
            require(
                sandbox(
                    tmp,
                    "python3",
                    "-I",
                    "-B",
                    "/source/" + revision + "/uif.pyz",
                    "version",
                )
            )
            release = root / revision
            if not release.exists():
                os.rename(tmp / revision, release)
            private(release)
            require(json.loads((release / "release.json").read_text()) == artifact)
            for name in ("uif.pyz", "uif.service"):
                require(
                    sha256((release / name).read_bytes()).hexdigest() == artifact[name]
                )
        require(
            self.pub.base_tip(target["repository"], target["base_branch"]) == revision
        )
        require(current.resolve(strict=True) == original)
        op["rollout"] = dict(previous=self.source, desired=artifact)
        self.j.save(op)
        self.j.event(op, stage="rollout", outcome="prepared", release=artifact)
        stopping = getattr(self.pub, "stopping", None)
        require(stopping is None or not stopping.is_set())
        replace_link(root, "previous", self.source["commit"])
        replace_link(root, "current", revision)
        # The user manager launches exactly one successor. The original
        # destination stage remains pending until useful behavior is observed.
        raise SystemExit(75)
