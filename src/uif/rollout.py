"""Release only an accepted, reviewed tree in a pre-authorized installation."""

import json
import os
from pathlib import Path
import re
import tempfile

from .build import contract, destination, git, resources, sandbox
from .deployment import _active_unit, _artifact, verify_service
from .engine import Hold, private, require
from .publisher import Publication
from .release import package


def _listening(port):
    """Require a loopback listener owned by this service invocation."""
    import socket

    for entry in Path("/proc/self/fd").iterdir():
        try:
            if entry.is_socket():
                with socket.fromfd(int(entry.name), socket.AF_INET, socket.SOCK_STREAM) as sock:
                    if (sock.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN)
                            and sock.getsockname() == ("127.0.0.1", port)):
                        return True
        except OSError:
            continue
    return False


class CoordinatedReleaseRequired(Hold):
    """The existing Operations configuration requires a coordinated release."""


def _sync_path(path, flags):
    fd = os.open(path, flags | os.O_RDONLY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def sync_install(root):
    _sync_path(root, os.O_DIRECTORY)


def _sync_release(directory):
    for name in ("uif.pyz", "uif.service", "release.json"):
        _sync_path(directory / name, 0)
    _sync_path(directory, os.O_DIRECTORY)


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
    def __init__(self, journal, running, publisher, enabled, *, paired=False):
        self.j = journal
        self.source = running
        self.pub = publisher
        self.enabled = enabled
        self.paired = paired

    def preflight(self):
        """Check whether this installer can preserve the configured consumers."""
        if self.paired:
            from .paired import check
            return check(self.j, self.source, self.pub.policy)
        require(self.enabled is True)
        config = Path.home() / ".config/uif"
        try:
            private(config)
        except FileNotFoundError:
            return
        for name in ("operations.json", "operations-remote.json", "sources.json"):
            try:
                (config / name).lstat()
            except FileNotFoundError:
                continue
            raise CoordinatedReleaseRequired(
                "Revision-pinned Operations requires a coordinated release"
            )

    def _verify_merge(self, op, target):
        observed = self.pub.lookup_merge(target, op["pr"])
        require(
            observed
            and observed.number == op["pr"]
            and observed.url == op["url"]
            and observed.merge_sha == op["merged"]["merge_sha"]
            and observed.tree == op["merged"]["tree"] == target.candidate_tree
        )

    def _coordinated(self, op):
        # Read back an owner-installed pair. This mode cannot publish,
        # switch a pointer, authorize a standalone upgrade or install code.
        from datetime import UTC, datetime
        from .ops_bundle import verify
        from .service import CONFIG, deployment_target, opening_health, read, service_invocation

        receipt = op["rollout"]
        require(receipt["desired"] == self.source and receipt["forward_from"] == receipt["previous"]["commit"])
        require(receipt["operation"] == op["op"] == op["target"]["operation_id"])
        require(receipt["generation"] == op["owner"] == self.j.generation)
        proof = verify_service(op, self.source, self.j.root)
        target = deployment_target(self.source, self.pub.policy, service_invocation())
        witness = json.loads(read(CONFIG / "operations-destination.json"))
        require(witness["target"] == target)
        opening_health(CONFIG, witness, datetime.now(UTC))
        from .ops_applicability import verify_running

        bundles = Path.home() / ".local/lib/uif-operations"
        try:
            for revision, pin in ((self.source["commit"], receipt["manifest"]),
                                  (receipt["previous"]["commit"], receipt["previous_manifest"])):
                verify(bundles / revision, revision, pin)
            local, remote = verify_running(CONFIG, target, receipt["manifest"])
            require(local != remote and _listening(local) and _listening(remote))
        except (OSError, LookupError, TypeError, ValueError, RuntimeError):
            raise Hold("coordinated bundle verification failed") from None
        return dict(proof, manifest=receipt["manifest"])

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
            if intent.get("coordinated") is True:
                self._coordinated(op)
            else:
                verify_service(op, self.source, self.j.root)
            return "successor_verified"
        require(self.source == intent["previous"])
        verify_artifacts(root, self.source)
        require(release_pointer(root, "current") == self.source["commit"])
        require("previous_before" in intent)
        require(release_pointer(root, "previous") == intent["previous_before"])
        return "original_selected"

    def __call__(self, op, text, *, before_switch=None):
        if op["contract"] != "service":
            # Engine.step validates each supplemental check profile and candidate
            # tree before destination readback. Earlier operations stay primary.
            routed = ("origin_project" in op and "qualification" in op
                      and op["target"]["repository"] != self.pub.policy.repository)
            return destination(op, text, routed=routed)
        requested = contract(text, op["paths"], repository=op.get("target", {}).get("repository"))
        require(requested == op["contract"])
        pending = op.get("rollout", {})
        if pending.get("coordinated") is True:
            if pending["desired"] == self.source:
                sync_install(Path.home() / ".local/lib/uif")
                return self._coordinated(op)
            require(self.paired and pending.get("automatic") is True and pending["previous"] == self.source)
        pin = self.preflight()
        revision = op["merged"]["merge_sha"]
        home = Path.home()
        root = home / ".local/lib/uif"
        private(root)
        original = self.source["commit"]
        if original == revision:
            # A successor may have started after a switch whose fsync failed.
            # Flush the pointer directory before accepting the running service.
            sync_install(root)
            return verify_service(op, self.source, self.j.root)
        require(op["stage"] == "destination" and not op.get("proof"))
        target = Publication(**op["target"])
        require(target.operation_id == op["op"])
        require(op["checks"]["candidate_sha"] == target.candidate_sha)
        require(op["checks"]["base_sha"] == target.base_sha)
        require(len(op["checks"]["checks"]) >= 2)
        require(op["merged"]["tree"] == target.candidate_tree)
        verify_artifacts(root, self.source)

        current = release_pointer(root, "current")
        previous = release_pointer(root, "previous")
        new_intent = "rollout" not in op
        if new_intent:
            require(current == original)
            self._verify_merge(op, target)
            if self.paired:
                artifact, successor_pin = self.prepare(root, target, revision, pin=pin)
            else:
                artifact = self.prepare(root, target, revision)
            intent = dict(previous=self.source, desired=artifact, previous_before=previous)
            if self.paired:
                intent.update(coordinated=True, automatic=True, operation=op["op"],
                              generation=self.j.generation, manifest=successor_pin, previous_manifest=pin)
        else:
            intent = op["rollout"]
        require(self.paired == (intent.get("automatic") is True))
        if self.paired:
            from .ops_bundle import verify
            require(intent["previous_manifest"] == pin and intent["operation"] == op["op"]
                    and intent["generation"] == op["owner"] == self.j.generation)
            verify(home / ".local/lib/uif-operations" / revision, revision, intent["manifest"])
        artifact = intent["desired"]
        require(intent["previous"] == self.source)
        require(artifact["commit"] == revision and artifact["tree"] == target.candidate_tree)
        require(artifact["uif.service"] == self.source["uif.service"])
        verify_artifacts(root, artifact)
        if current == revision:
            require(previous == original)
        else:
            require(current == original)
            require(previous == original or (
                "previous_before" in intent and previous == intent["previous_before"]
            ))
        if "forward_from" not in intent:
            if not new_intent:
                # Older intents kept both artifacts but did not prove forward
                # ancestry. Recertify the same release before resuming the switch.
                self._verify_merge(op, target)
                require(self.prepare(root, target, revision) == artifact)
            intent["forward_from"] = original
            op["rollout"] = intent
            self.j.save(op)
        require(intent["forward_from"] == original)
        if new_intent:
            self.j.event(op, stage="rollout", outcome="prepared", release=artifact)

        # The release and rollback must survive a power loss before either link
        # can refer to the new installation state.
        _sync_release(root / original)
        _sync_release(root / revision)
        sync_install(root)

        def authorize(expected_current, expected_previous):
            require(callable(before_switch))
            stopping = getattr(self.pub, "stopping", None)
            require(stopping is None or not stopping.is_set())
            self._verify_merge(op, target)
            # Remote ownership reads may block while the installed unit drifts.
            # Finish them before the manager read, then recheck the local lease.
            local_authority = before_switch()
            require(callable(local_authority))
            _active_unit(home, root / expected_current, self.source["uif.service"])
            require(self.preflight() == pin)
            require(release_pointer(root, "current") == expected_current)
            require(release_pointer(root, "previous") == expected_previous)
            local_authority()
            require(stopping is None or not stopping.is_set())

        if current == original:
            if previous != original:
                authorize(original, previous)
                replace_link(root, "previous", original)
            authorize(original, original)
            replace_link(root, "current", revision)
        else:
            authorize(revision, original)
        require(release_pointer(root, "current") == revision)
        require(release_pointer(root, "previous") == original)
        # The user manager launches exactly one successor. The original
        # destination stage remains pending until useful behavior is observed.
        raise SystemExit(75)

    def prepare(self, root, target, revision, *, pin=None):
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
                target.base_branch,
                "--",
                "https://github.com/" + target.repository + ".git",
                str(checkout),
            )
            # The branch may have accepted newer source work. Install only the
            # original accepted merge and prove it advances the running release.
            original = self.source["commit"]
            require(git(checkout, "merge-base", original, revision) == original)
            require(git(checkout, "merge-base", revision, "HEAD") == revision)
            git(checkout, "checkout", "--detach", revision)
            require(git(checkout, "rev-parse", "HEAD^{tree}") == target.candidate_tree)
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
            if pin is not None:
                from .paired import prepare
                return artifact, prepare(checkout, self.source, revision, pin)
            return artifact
