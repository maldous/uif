"""Release only an accepted, reviewed tree in a pre-authorized installation."""

import json
import os
from pathlib import Path
import re
import tempfile

from .build import contract, destination, git, resources, sandbox
from .deployment import _artifact, verify_service
from .engine import require, private
from .release import package


def sync_install(root):
    fd = os.open(root, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def replace_link(root, name, revision):
    link = root / name
    require(not link.exists() or link.is_symlink())
    with tempfile.TemporaryDirectory(dir=root) as scratch:
        pointer = Path(scratch) / name
        pointer.symlink_to(revision)
        os.replace(pointer, link)
    sync_install(root)
    require(link.resolve(strict=True) == root / revision)


def release_pointer(root, name):
    link = root / name
    if name == "previous" and not link.exists() and not link.is_symlink():
        return None
    require(link.is_symlink())
    directory = link.resolve(strict=True)
    require(directory.parent == root and re.fullmatch("[0-9a-f]{40}", directory.name))
    private(directory)
    require(directory.is_dir())
    return directory.name


def verify_artifacts(root, expected):
    require(expected["schema"] == 1)
    require(all(re.fullmatch("[0-9a-f]{40}", expected[key]) for key in ("commit", "tree")))
    release = root / expected["commit"]
    private(release)
    manifest = release / "release.json"
    private(manifest)
    require(manifest.is_file() and manifest.stat().st_size <= 65536)
    require(json.loads(manifest.read_text()) == expected)
    for name in ("uif.pyz", "uif.service"):
        require(_artifact(release / name) == expected[name])


class Rollout:
    def __init__(self, journal, running, publisher, enabled):
        self.j = journal
        self.source = running
        self.pub = publisher
        self.enabled = enabled

    def reconcile_stopped(self, op):
        """Observe, never switch, after cancellation of a staged release."""
        root = Path.home() / ".local/lib/uif"
        private(root)
        intent = op["rollout"]
        require(op["contract"] == "service")
        require(intent["desired"]["commit"] == op["merged"]["merge_sha"])
        require(intent["desired"]["tree"] == op["merged"]["tree"])
        if self.source == intent["desired"]:
            # A real successor must prove a healthy launch. A symlink alone
            # cannot establish whether the transition actually completed.
            sync_install(root)
            verify_service(op, self.source, self.j.root)
            return "successor_verified"
        require(self.source == intent["previous"])
        verify_artifacts(root, self.source)
        require(release_pointer(root, "current") == self.source["commit"])
        require("previous_before" in intent)
        require(release_pointer(root, "previous") == intent["previous_before"])
        return "original_selected"

    def __call__(self, op, text, *, before_switch=None):
        requested = contract(text, op["paths"], repository=op.get("target", {}).get("repository"))
        require(requested == op["contract"])
        if requested != "service":
            return destination(op, text)
        require(self.enabled is True)
        revision = op["merged"]["merge_sha"]
        root = Path.home() / ".local/lib/uif"
        private(root)
        original = self.source["commit"]
        if original == revision:
            # A successor may have started after a switch whose fsync failed.
            # Flush the pointer directory before accepting the running service.
            sync_install(root)
            return verify_service(op, self.source, self.j.root)
        require(op["stage"] == "destination" and not op.get("proof"))
        target = op["target"]
        require(op["checks"]["candidate_sha"] == target["candidate_sha"])
        require(op["checks"]["base_sha"] == target["base_sha"])
        require(len(op["checks"]["checks"]) >= 2)
        require(op["merged"]["tree"] == target["candidate_tree"])
        verify_artifacts(root, self.source)

        current = release_pointer(root, "current")
        previous = release_pointer(root, "previous")
        new_intent = "rollout" not in op
        if new_intent:
            require(current == original)
            require(self.pub.base_tip(target["repository"], target["base_branch"]) == revision)
            artifact = self.prepare(root, target, revision)
            intent = dict(previous=self.source, desired=artifact, previous_before=previous)
        else:
            intent = op["rollout"]
        artifact = intent["desired"]
        require(intent["previous"] == self.source)
        require(artifact["commit"] == revision and artifact["tree"] == target["candidate_tree"])
        require(artifact["uif.service"] == self.source["uif.service"])
        verify_artifacts(root, artifact)
        if current == revision:
            require(previous == original)
        else:
            require(current == original)
            require(previous == original or (
                "previous_before" in intent and previous == intent["previous_before"]
            ))
        require(self.pub.base_tip(target["repository"], target["base_branch"]) == revision)
        if new_intent:
            op["rollout"] = intent
            self.j.save(op)
            self.j.event(op, stage="rollout", outcome="prepared", release=artifact)

        def authorize(expected_current, expected_previous):
            require(callable(before_switch))
            stopping = getattr(self.pub, "stopping", None)
            require(stopping is None or not stopping.is_set())
            require(self.pub.base_tip(target["repository"], target["base_branch"]) == revision)
            before_switch()
            require(release_pointer(root, "current") == expected_current)
            require(release_pointer(root, "previous") == expected_previous)
            require(stopping is None or not stopping.is_set())

        if current == original:
            if previous != original:
                authorize(original, previous)
                replace_link(root, "previous", original)
            else:
                sync_install(root)
            authorize(original, original)
            replace_link(root, "current", revision)
        else:
            sync_install(root)
            authorize(revision, original)
        require(release_pointer(root, "current") == revision)
        require(release_pointer(root, "previous") == original)
        # The user manager launches exactly one successor. The original
        # destination stage remains pending until useful behavior is observed.
        raise SystemExit(75)

    def prepare(self, root, target, revision):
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
            return artifact
