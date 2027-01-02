"""Temporary installations and an isolated journal. Never invoke systemctl."""

import errno
import json
import os
import subprocess
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from dataclasses import replace as replace_receipt
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from io import StringIO
from pathlib import Path
from subprocess import check_output
from unittest.mock import Mock, patch
from uuid import uuid4

from uif.build import git
from uif.deployment import verify_service
from uif.engine import Hold, Journal, stamp
from uif.ops_history import History
from uif.ops_recovery import RecoveryHost, RecoveryState
from uif.publisher import MergeReceipt, Publication, PublicationBlocked
from uif.rollout import (
    CoordinatedReleaseRequired,
    Rollout,
    _sync_path,
    replace_link,
    sync_install,
)


class ServiceAcceptance(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.enterContext(redirect_stdout(StringIO()))
        self.root = self.home / ".local/state/uif"
        self.installs = self.home / ".local/lib/uif"
        self.installs.mkdir(mode=0o700, parents=True)
        self.running = self.install("current", "a", "b")
        self.rollback = self.install("previous", "c", "d")
        self.unit = self.home / ".config/systemd/user/uif.service"
        self.unit.parent.mkdir(parents=True)
        self.unit.symlink_to(self.installs / "current/uif.service")
        self.argv = self.enterContext(
            patch("sys.argv", [str(self.installs / "current/uif.pyz"), "serve"])
        )
        self.props = {
            "Id": "uif.service",
            "LoadState": "loaded",
            "ActiveState": "active",
            "SubState": "running",
            "MainPID": str(os.getpid()),
            "FragmentPath": str(self.unit),
            "NeedDaemonReload": "no",
            "DropInPaths": "",
        }
        self.show = self.enterContext(patch("uif.deployment.subprocess.check_output"))
        self.show.side_effect = lambda *args, **kwargs: "".join(
            f"{key}={value}\n" for key, value in self.props.items()
        )
        self.journal = Journal(self.root, {}, bootstrap=True)
        self.addCleanup(self.journal.close)
        cutoff = stamp()
        self.journal.activate({"server_time": cutoff, "cursor": cutoff, "existing_ids": []})
        self.op = {
            "contract": "service",
            "owner": self.journal.generation,
            "rollout": {"desired": self.running.copy(), "previous": self.rollback.copy()},
            "target": {"candidate_tree": self.running["tree"]},
            "merged": {"merge_sha": self.running["commit"], "tree": self.running["tree"]},
        }
        self.start()
        self.poll()

    def install(self, link, commit, tree):
        release = {"commit": commit * 40, "tree": tree * 40, "schema": 1}
        directory = self.installs / release["commit"]
        directory.mkdir(parents=True, mode=0o700)
        (self.installs / link).symlink_to(directory)
        with zipfile.ZipFile(directory / "uif.pyz", "w") as app:
            app.writestr("uif/revision.py", f"SOURCE = {release!r}\n")
            app.writestr("__main__.py", "from uif.service import main\nmain()\n")
            app.writestr("uif/service.py", "def main(): pass\n")
        (directory / "uif.service").write_text("[Service]\nType=notify\n")
        for name in ("uif.pyz", "uif.service"):
            release[name] = sha256((directory / name).read_bytes()).hexdigest()
            (directory / name).chmod(0o600)
        (directory / "release.json").write_text(json.dumps(release, sort_keys=True))
        (directory / "release.json").chmod(0o600)
        return release

    def start(self, pid=None):
        self.journal.event(
            {}, stage="startup", pid=pid or os.getpid(), outcome="running", source=self.running
        )

    def poll(self, **changes):
        with self.journal.db:
            self.journal.db.execute("UPDATE activation SET scans=scans+1, last_sync=?", (stamp(),))
        self.journal.event(
            {},
            **(
                {"stage": "poll", "outcome": "success", "source": self.running, "pid": os.getpid()}
                | changes
            ),
        )

    def roll_event_history(self, *, pinned=2):
        timestamp = stamp()
        event = json.dumps({"at": timestamp, "stage": "build", "outcome": "success"})
        with self.journal.db:
            self.journal.db.executemany(
                "insert into events(at,op,data) values(?,?,?)",
                ((timestamp, "fixture-operation", event) for _ in range(10_040)),
            )
        self.poll()
        self.assertEqual(
            self.journal.db.execute("select count(*) from events").fetchone(), (10_000 + pinned,)
        )

    def check(self):
        return verify_service(self.op, self.running, self.root)

    def test_stable_evidence_rechecks_active_process_and_healthy_intake(self):
        proof = self.check()
        self.assertEqual(
            proof,
            {
                "kind": "service",
                "commit": self.running["commit"],
                "tree": self.running["tree"],
                "artifact": self.running["uif.pyz"],
                "destination": "uif.service",
            },
        )
        self.poll()
        self.assertEqual(self.check(), proof)
        self.assertEqual(self.show.call_count, 2)
        self.assertEqual(
            self.show.call_args.args[0][:4], ["/usr/bin/systemctl", "--user", "show", "uif.service"]
        )

    def test_rollout_rechecks_successor_without_repeating_deployment(self):
        expected = self.check()
        self.op.update(paths=["src/uif/engine.py"], stage="evidence", proof=expected)
        unit_bytes = self.unit.read_bytes()
        self.unit.unlink()
        self.unit.write_bytes(unit_bytes)
        self.unit.chmod(0o600)
        rollout = Rollout(self.journal, self.running, None, True)
        with patch("uif.rollout.replace_link") as replace:
            self.assertEqual(rollout(self.op, "Correct issue recovery"), expected)
            replace.assert_not_called()

    def prepare_rollout(self):
        desired = self.install("candidate", "e", "f")
        (self.installs / "candidate").unlink()
        self.op.pop("rollout")
        operation = str(uuid4())
        url = "https://github.com/fixture/repo/pull/1"
        self.op.update(
            id="fixture-issue",
            op=operation,
            stage="destination",
            paths=["src/uif/engine.py"],
            merged={"merge_sha": desired["commit"], "tree": desired["tree"]},
            pr=1,
            url=url,
            target={
                "repository": "fixture/repo",
                "branch": "feature/fixture-" + operation,
                "base_branch": "develop",
                "candidate_sha": "a" * 40,
                "base_sha": "b" * 40,
                "candidate_tree": desired["tree"],
                "operation_id": operation,
            },
            checks={"candidate_sha": "a" * 40, "base_sha": "b" * 40, "checks": [1, 2]},
        )
        with self.journal.db:
            self.journal.db.execute(
                "INSERT INTO operations VALUES (?, ?, ?)",
                (self.op["id"], self.op["stage"], json.dumps(self.op)),
            )
        publisher = Mock(stopping=None)
        publisher.lookup_merge.return_value = MergeReceipt(
            1, url, desired["commit"], desired["tree"], desired["commit"]
        )
        rollout = Rollout(self.journal, self.running, publisher, True)
        prepare = self.enterContext(patch.object(rollout, "prepare", return_value=desired))
        return rollout, desired, prepare

    def test_automatic_pair_persists_both_digests_and_recovers_between_links(self):
        rollout, desired, prepare = self.prepare_rollout()
        rollout.enabled = False
        rollout.paired = True
        prepare.return_value = desired, "b" * 64
        with patch("uif.paired.check", return_value="a" * 64), patch("uif.ops_bundle.verify"):
            with self.assertRaises(Hold):
                rollout(self.op, "Correct issue recovery", before_switch=Mock(side_effect=[Mock(), Hold()]))
            original = self.journal.active()[0]
            intent = original["rollout"]
            self.assertTrue(intent["automatic"])
            self.assertEqual(intent["previous_manifest"], "a" * 64)
            self.assertEqual(intent["manifest"], "b" * 64)
            with self.assertRaises(SystemExit) as exit_request:
                rollout(original, "Correct issue recovery", before_switch=Mock())
            self.assertEqual(exit_request.exception.code, 75)
            self.assertEqual((self.installs / "current").resolve().name, desired["commit"])
            prepare.assert_called_once()

    def test_release_requires_authority_before_each_pointer_and_after_interruption(self):
        rollout, desired, prepare = self.prepare_rollout()
        current = self.installs / "current"
        previous = self.installs / "previous"
        with self.assertRaises(Hold):
            rollout(self.op, "Correct issue recovery")
        self.assertEqual(previous.resolve().name, self.rollback["commit"])
        self.assertEqual(current.resolve().name, self.running["commit"])
        check = Mock(side_effect=[Mock(), Hold("revoked")])
        with self.assertRaises(Hold):
            rollout(self.journal.active()[0], "Correct issue recovery", before_switch=check)
        self.assertEqual(check.call_count, 2)
        self.assertEqual(previous.resolve().name, self.running["commit"])
        self.assertEqual(current.resolve().name, self.running["commit"])
        check = Mock(side_effect=Hold("still revoked"))
        with self.assertRaises(Hold):
            rollout(self.journal.active()[0], "Correct issue recovery", before_switch=check)
        self.assertEqual(current.resolve().name, self.running["commit"])
        replace_link(self.installs, "current", desired["commit"])
        with self.assertRaises(Hold):
            rollout(self.journal.active()[0], "Correct issue recovery", before_switch=check)
        self.assertEqual(check.call_count, 2)
        self.assertNotIn("proof", self.journal.active()[0])
        prepare.assert_called_once()

    def test_loaded_unit_drift_holds_at_both_pointer_changes_and_recovers(self):
        rollout, desired, prepare = self.prepare_rollout()
        current = self.installs / "current"
        previous = self.installs / "previous"

        with patch.dict(self.props, {"NeedDaemonReload": "yes"}), self.assertRaises(Hold):
            rollout(self.op, "Correct issue recovery", before_switch=Mock())
        self.assertEqual(current.resolve().name, self.running["commit"])
        self.assertEqual(previous.resolve().name, self.rollback["commit"])

        show = self.show.side_effect

        def drift_at_current(*args, **kwargs):
            if self.show.call_count == 2:
                self.props["DropInPaths"] = "fixture.conf"
            return show(*args, **kwargs)

        self.show.reset_mock()
        with (
            patch.dict(self.props),
            patch.object(self.show, "side_effect", drift_at_current),
            self.assertRaises(Hold),
        ):
            rollout(self.journal.active()[0], "Correct issue recovery", before_switch=Mock())
        self.assertEqual(self.show.call_count, 2)
        self.assertEqual(current.resolve().name, self.running["commit"])
        self.assertEqual(previous.resolve().name, self.running["commit"])

        with self.assertRaises(SystemExit) as handoff:
            rollout(self.journal.active()[0], "Correct issue recovery", before_switch=Mock())
        self.assertEqual(handoff.exception.code, 75)
        self.assertEqual(current.resolve().name, desired["commit"])
        prepare.assert_called_once()

    def test_loaded_unit_drift_holds_replayed_successor_handoff(self):
        rollout, desired, _ = self.prepare_rollout()
        with self.assertRaises(SystemExit):
            rollout(self.op, "Correct issue recovery", before_switch=Mock())
        with (
            patch.dict(self.props, {"MainPID": "0"}),
            patch("uif.rollout.replace_link") as replace,
            self.assertRaises(Hold),
        ):
            rollout(self.journal.active()[0], "Correct issue recovery", before_switch=Mock())
        replace.assert_not_called()
        self.assertEqual((self.installs / "current").resolve().name, desired["commit"])
        self.assertNotIn("proof", self.journal.active()[0])

    def test_unit_drift_during_tracker_read_blocks_each_link_and_handoff(self):
        rollout, desired, _ = self.prepare_rollout()
        current = self.installs / "current"
        previous = self.installs / "previous"
        for edge, expected_previous in ((1, self.rollback), (2, self.running)):
            check = Mock()

            def read_tracker():
                check()
                if check.call_count == edge:
                    self.props["NeedDaemonReload"] = "yes"
                return Mock()

            with self.subTest(edge=edge), patch.dict(self.props), self.assertRaises(Hold):
                rollout(self.journal.active()[0], "Correct issue recovery", before_switch=read_tracker)
            self.assertEqual(current.resolve().name, self.running["commit"])
            self.assertEqual(previous.resolve().name, expected_previous["commit"])
        replace_link(self.installs, "current", desired["commit"])
        check.reset_mock()
        edge = 1
        with patch.dict(self.props), self.assertRaises(Hold):
            rollout(self.journal.active()[0], "Correct issue recovery", before_switch=read_tracker)
        self.assertEqual(current.resolve().name, desired["commit"])

    def test_final_lease_recheck_runs_after_each_unit_read(self):
        rollout, _, _ = self.prepare_rollout()
        show = self.show.side_effect
        current = self.installs / "current"
        previous = self.installs / "previous"

        for edge, expected_previous in ((1, self.rollback), (2, self.running)):
            expired = False

            def read_unit(*args, **kwargs):
                nonlocal expired
                if self.show.call_count == edge:
                    expired = True
                return show(*args, **kwargs)

            def local_authority():
                if expired:
                    raise Hold("fixture lease expired")

            self.show.reset_mock()
            self.show.side_effect = read_unit
            try:
                with self.subTest(edge=edge), self.assertRaisesRegex(Hold, "fixture lease expired"):
                    rollout(self.journal.active()[0], "Correct issue recovery",
                            before_switch=lambda: local_authority)
            finally:
                self.show.side_effect = show
            self.assertEqual(self.show.call_count, edge)
            self.assertEqual(current.resolve().name, self.running["commit"])
            self.assertEqual(previous.resolve().name, expected_previous["commit"])

    def test_revision_pinned_operations_holds_before_preparation(self):
        rollout, _, prepare = self.prepare_rollout()
        config = self.home / ".config/uif"
        config.mkdir(mode=0o700, parents=True)
        rollout.preflight()
        source = self.op | {"contract": "source", "paths": ["README.md"]}
        for name in ("operations.json", "operations-remote.json", "sources.json"):
            pin = config / name
            # A missing configuration target still requires owner reconciliation.
            pin.symlink_to(config / "unavailable")
            with self.subTest(name=name):
                with self.assertRaises(CoordinatedReleaseRequired):
                    rollout.preflight()
                with self.assertRaises(CoordinatedReleaseRequired):
                    rollout(self.op, "Correct issue recovery", before_switch=Mock())
                self.assertEqual(rollout(source, "Correct issue recovery")["kind"], "source")
            pin.unlink()
        prepare.assert_not_called()
        self.assertNotIn("rollout", self.journal.active()[0])
        self.assertEqual((self.installs / "current").resolve().name, self.running["commit"])
        self.assertEqual((self.installs / "previous").resolve().name, self.rollback["commit"])

    def test_operations_pin_added_during_authority_check_blocks_current_switch(self):
        rollout, _, prepare = self.prepare_rollout()
        config = self.home / ".config/uif"
        config.mkdir(mode=0o700, parents=True)
        before_switch = Mock(side_effect=[None, None])

        def configure_on_current_check():
            before_switch()
            if before_switch.call_count == 2:
                (config / "operations.json").touch()
            return Mock()

        with self.assertRaises(CoordinatedReleaseRequired):
            rollout(self.op, "Correct issue recovery", before_switch=configure_on_current_check)
        self.assertEqual(before_switch.call_count, 2)
        prepare.assert_called_once()
        self.assertEqual((self.installs / "current").resolve().name, self.running["commit"])
        self.assertEqual((self.installs / "previous").resolve().name, self.running["commit"])
        self.assertNotIn("proof", self.journal.active()[0])

    def test_owner_coordinated_readback_requires_live_pair_and_rollback(self):
        from uif import service
        config = self.home / ".config/uif"
        config.mkdir(mode=0o700, parents=True)
        policy = Mock(repository="example/test", base_branch="develop")
        rollout = Rollout(self.journal, self.running, Mock(policy=policy), False)
        invocation = "1" * 32
        target = service.deployment_target(self.running, policy, invocation)
        operation = str(uuid4())
        self.op.update(paths=["src/uif/engine.py"], stage="destination", op=operation)
        self.op["target"]["operation_id"] = operation
        manifest = self.home / ".local/lib/uif-operations" / self.running["commit"] / "manifest.json"
        manifest.parent.mkdir(parents=True)
        manifest.write_bytes(b"fixture")
        manifest.chmod(0o400)
        digest = sha256(manifest.read_bytes()).hexdigest()
        self.op["rollout"].update(coordinated=True, manifest=digest, previous_manifest="b" * 64,
                                  operation=operation,
                                  generation=self.journal.generation, forward_from=self.rollback["commit"])
        for name in ("operations", "operations-remote", "sources", "operations-destination"):
            path = config / (name + ".json")
            path.write_text(json.dumps(dict(release=self.running["commit"], manifest=digest, port=3012,
                                            acceptance=dict(target=target), target=target)))
            path.chmod(0o600)
        with (patch.object(service, "CONFIG", config),
              patch.object(service, "service_invocation", return_value=invocation),
              patch("uif.ops_applicability.verify_running", return_value=(3012, 3013)) as running,
              patch("uif.rollout._listening", return_value=True) as listening,
              patch("uif.ops_bundle.verify") as verify_pair,
              patch.object(service, "opening_health") as health):
            self.assertEqual(rollout(self.op, "Correct issue recovery")["manifest"], digest)
            self.assertEqual([c.args[1:] for c in verify_pair.call_args_list],
                             [(self.running["commit"], digest), (self.rollback["commit"], "b" * 64)])
            for failures in ([None, ValueError()], [ValueError()]):
                verify_pair.side_effect = failures
                with self.assertRaises(Hold):
                    rollout(self.op, "Correct issue recovery")
            verify_pair.side_effect = None
            listening.side_effect = [True, False]
            with self.assertRaises(Hold):
                rollout(self.op, "Correct issue recovery")
            listening.side_effect = None
            health.side_effect = Hold()
            with self.assertRaises(Hold):
                rollout(self.op, "Correct issue recovery")
            health.side_effect = None
            running.assert_called_with(config, target, digest)
            running.return_value = (3012, 3012)
            with self.assertRaises(Hold):
                rollout(self.op, "Correct issue recovery")
            with self.assertRaises(Hold):
                rollout.reconcile_stopped(self.op)
            running.side_effect = ValueError()
            self.op["rollout"]["manifest"] = "f" * 64
            with self.assertRaises(Hold):
                rollout(self.op, "Correct issue recovery")
            with self.assertRaises(Hold):
                rollout.preflight()

    def test_operations_pin_prevents_core_only_successor_acceptance(self):
        self.op.update(paths=["src/uif/engine.py"], stage="destination")
        config = self.home / ".config/uif"
        config.mkdir(mode=0o700, parents=True)
        (config / "operations.json").touch()
        rollout = Rollout(self.journal, self.running, None, True)
        with self.assertRaises(CoordinatedReleaseRequired):
            rollout(self.op, "Correct issue recovery")
        self.show.assert_not_called()
        self.assertNotIn("proof", self.op)

    def test_canceled_release_cannot_settle_with_partial_or_unconfirmed_switch(self):
        rollout, desired, _ = self.prepare_rollout()
        with self.assertRaises(Hold):
            rollout(self.op, "Correct issue recovery", before_switch=Mock(side_effect=Hold()))
        stored = self.journal.active()[0]
        self.assertEqual(rollout.reconcile_stopped(stored), "original_selected")
        for name, revision in (("previous", self.running["commit"]), ("current", desired["commit"])):
            replace_link(self.installs, name, revision)
            with patch("uif.rollout.replace_link") as replace, self.assertRaises(Hold):
                rollout.reconcile_stopped(stored)
            replace.assert_not_called()
        self.assertNotIn("proof", stored)

    def test_canceled_release_requires_live_successor_evidence(self):
        self.op["merged"]["tree"] = self.running["tree"]
        rollout = Rollout(self.journal, self.running, None, True)
        self.assertEqual(rollout.reconcile_stopped(self.op), "successor_verified")
        self.props["ActiveState"] = "inactive"
        with self.assertRaises(Hold):
            rollout.reconcile_stopped(self.op)

    def test_rollout_switches_pointers_and_requests_successor(self):
        rollout, desired, prepare = self.prepare_rollout()
        rollout.pub.lookup_merge.return_value = replace_receipt(
            rollout.pub.lookup_merge.return_value, base_tip="9" * 40
        )
        with patch("uif.rollout.sync_install", wraps=sync_install) as synced:
            with self.assertRaises(SystemExit) as handoff:
                rollout(self.op, "Correct issue recovery", before_switch=Mock())
        self.assertEqual(handoff.exception.code, 75)
        self.assertEqual(synced.call_count, 3)
        prepare.assert_called_once()
        self.assertEqual((self.installs / "current").resolve(), self.installs / desired["commit"])
        self.assertEqual((self.installs / "previous").resolve(), self.installs / self.running["commit"])
        stored = self.journal.active()[0]
        self.assertEqual(stored["rollout"]["desired"], desired)
        self.assertEqual(stored["rollout"]["previous_before"], self.rollback["commit"])
        self.assertEqual(stored["rollout"]["forward_from"], self.running["commit"])
        self.assertEqual(stored["stage"], "destination")
        self.assertNotIn("proof", stored)

    def test_rollout_rejects_a_missing_or_changed_original_merge(self):
        rollout, _, prepare = self.prepare_rollout()
        receipt = rollout.pub.lookup_merge.return_value
        with patch.dict(self.op, {"op": str(uuid4())}), self.assertRaises(Hold):
            rollout(self.op, "Correct issue recovery", before_switch=Mock())
        rollout.pub.lookup_merge.assert_not_called()
        incorrect = (
            None,
            replace_receipt(receipt, number=2),
            replace_receipt(receipt, url="https://github.com/fixture/repo/pull/2"),
            replace_receipt(receipt, merge_sha="0" * 40),
            replace_receipt(receipt, tree="0" * 40),
        )
        for observed in incorrect:
            with self.subTest(observed=observed), self.assertRaises(Hold):
                rollout.pub.lookup_merge.return_value = observed
                rollout(self.op, "Correct issue recovery", before_switch=Mock())
        prepare.assert_not_called()
        self.assertNotIn("rollout", self.journal.active()[0])

    def test_rechecks_original_merge_before_each_pointer(self):
        rollout, _, _ = self.prepare_rollout()
        receipt = rollout.pub.lookup_merge.return_value
        rollout.pub.lookup_merge.side_effect = [
            receipt,
            replace_receipt(receipt, base_tip="9" * 40),
            None,
        ]
        with self.assertRaises(Hold):
            rollout(self.op, "Correct issue recovery", before_switch=Mock())
        self.assertEqual(rollout.pub.lookup_merge.call_count, 3)
        self.assertEqual((self.installs / "current").resolve().name, self.running["commit"])
        self.assertEqual((self.installs / "previous").resolve().name, self.running["commit"])
        self.assertNotIn("proof", self.journal.active()[0])

    def test_prepare_uses_exact_forward_merge_under_advanced_protected_branch(self):
        repository = self.home / "repository"
        repository.mkdir()
        git(repository, "init", "--initial-branch=develop")
        (repository / "systemd").mkdir()
        (repository / "systemd/uif.service").write_bytes(self.unit.read_bytes())
        app = repository / "src/uif/service.py"
        app.parent.mkdir(parents=True)
        app.write_text("def main(): pass\n")
        git(repository, "add", ".")
        git(repository, "commit", "-m", "Installed revision")
        original = git(repository, "rev-parse", "HEAD")
        operation = str(uuid4())
        branch = "feature/fixture-" + operation
        git(repository, "checkout", "-b", branch)
        app.write_text("def main(): return 1\n")
        git(repository, "commit", "-am", "Service update")
        candidate = git(repository, "rev-parse", "HEAD")
        git(repository, "checkout", "develop")
        git(repository, "merge", "--no-ff", "-m", "Accept service update", branch)
        revision = git(repository, "rev-parse", "HEAD")
        tree = git(repository, "rev-parse", "HEAD^{tree}")
        (repository / "README.md").write_text("Later source-only change\n")
        git(repository, "add", "README.md")
        git(repository, "commit", "-m", "Later source-only change")
        advanced = git(repository, "rev-parse", "HEAD")
        target = Publication(
            "fixture/repo", branch, "develop", original, candidate, tree, operation,
        )

        def local_git(directory, *args):
            if args[0] == "clone":
                self.assertEqual(args[-2], "https://github.com/fixture/repo.git")
                args = (*args[:-2], str(repository), args[-1])
            return git(directory, *args)

        running = self.running | {"commit": original}
        rollout = Rollout(self.journal, running, None, True)
        with (
            patch("uif.rollout.git", side_effect=local_git),
            patch("uif.rollout.resources"),
            patch("uif.rollout.sandbox", return_value=True),
            patch("uif.release.subprocess.check_output", new=check_output),
        ):
            artifact = rollout.prepare(self.installs, target, revision)
            self.assertEqual(artifact["commit"], revision)
            self.assertEqual(artifact["tree"], tree)
            self.assertFalse((self.installs / advanced).exists())
            with patch.dict(running, {"commit": advanced}), self.assertRaises(Hold):
                rollout.prepare(self.installs, target, revision)

            git(repository, "checkout", "--detach", original)
            git(repository, "branch", "-f", "develop", original)
            with self.assertRaises(Hold):
                rollout.prepare(self.installs, target, revision)

    def test_artifact_sync_failures_leave_both_pointers_unchanged(self):
        rollout, desired, prepare = self.prepare_rollout()
        current = self.installs / "current"
        previous = self.installs / "previous"
        critical = [self.installs]
        for release in (self.running, desired):
            directory = self.installs / release["commit"]
            critical.extend(directory / name for name in ("uif.pyz", "uif.service", "release.json"))
            critical.append(directory)

        for failed_path in critical:
            def fail_sync(path, flags):
                if path == failed_path:
                    raise OSError(errno.EIO, "fixture release sync failed")
                _sync_path(path, flags)

            with self.subTest(path=failed_path):
                with (
                    patch("uif.rollout._sync_path", side_effect=fail_sync),
                    patch("uif.rollout.replace_link") as replace,
                    self.assertRaises(OSError) as failed,
                ):
                    rollout(self.journal.active()[0], "Correct issue recovery", before_switch=Mock())
                self.assertEqual(failed.exception.errno, errno.EIO)
                replace.assert_not_called()
                self.assertEqual(current.resolve().name, self.running["commit"])
                self.assertEqual(previous.resolve().name, self.rollback["commit"])
                self.assertEqual(self.journal.active()[0]["rollout"]["desired"], desired)

        with self.assertRaises(SystemExit) as handoff:
            rollout(self.journal.active()[0], "Correct issue recovery", before_switch=Mock())
        self.assertEqual(handoff.exception.code, 75)
        self.assertEqual(current.resolve().name, desired["commit"])
        prepare.assert_called_once()

    def assert_rollout_recovers_fsync_failure(self, failed_link):
        rollout, desired, prepare = self.prepare_rollout()
        current = self.installs / "current"
        previous = self.installs / "previous"
        switched = failed_link == "current"

        def fail_after_replace(root):
            link = current if switched else previous
            selected = desired if switched else self.running
            if link.resolve().name == selected["commit"]:
                raise OSError(errno.EIO, "fixture directory fsync failed")
            sync_install(root)

        with patch("uif.rollout.sync_install", side_effect=fail_after_replace):
            with self.assertRaises(OSError) as failed:
                rollout(self.journal.active()[0], "Correct issue recovery", before_switch=Mock())
        self.assertEqual(failed.exception.errno, errno.EIO)
        intent = self.journal.active()[0]["rollout"]
        self.assertEqual(previous.resolve().name, self.running["commit"])
        self.assertEqual(
            current.resolve().name, desired["commit"] if switched else self.running["commit"]
        )

        rollout.pub.lookup_merge.return_value = replace_receipt(
            rollout.pub.lookup_merge.return_value, base_tip="9" * 40
        )

        if switched:
            # The pointer already changed, but a second sync failure still
            # cannot authorize handing off to the successor.
            with (
                patch("uif.rollout.replace_link") as replace,
                patch("uif.rollout.sync_install", side_effect=OSError(errno.EIO, "fixture")),
                self.assertRaises(OSError),
            ):
                rollout(self.journal.active()[0], "Correct issue recovery", before_switch=Mock())
            replace.assert_not_called()

        with (
            patch("uif.rollout.replace_link", wraps=replace_link) as replace,
            patch("uif.rollout.sync_install", wraps=sync_install) as synced,
            self.assertRaises(SystemExit) as handoff,
        ):
            rollout(self.journal.active()[0], "Correct issue recovery", before_switch=Mock())
        if switched:
            replace.assert_not_called()
        else:
            replace.assert_called_once_with(self.installs, "current", desired["commit"])
        self.assertEqual(handoff.exception.code, 75)
        self.assertEqual(synced.call_count, 1 if switched else 2)
        self.assertEqual(current.resolve().name, desired["commit"])
        self.assertEqual(self.journal.active()[0]["rollout"], intent)
        self.assertNotIn("proof", self.journal.active()[0])
        prepare.assert_called_once()

    def test_rollout_retries_fsync_after_current_replacement(self):
        self.assert_rollout_recovers_fsync_failure("current")

    def test_rollout_retries_fsync_after_previous_replacement(self):
        self.assert_rollout_recovers_fsync_failure("previous")

    def test_rollout_recovery_holds_divergent_branch_artifact_or_intent(self):
        rollout, _, _ = self.prepare_rollout()
        with self.assertRaises(SystemExit):
            rollout(self.op, "Correct issue recovery", before_switch=Mock())
        stored = self.journal.active()[0]
        with (
            patch.object(rollout.pub.lookup_merge, "side_effect", PublicationBlocked("divergence")),
            patch("uif.rollout.replace_link") as replace,
            self.assertRaises(PublicationBlocked),
        ):
            rollout(stored, "Correct issue recovery", before_switch=Mock())
        replace.assert_not_called()

        for obj, change in (
            (stored["rollout"]["desired"], {"uif.pyz": "wrong"}),
            (stored["rollout"], {"previous": self.rollback}),
            (stored["rollout"], {"forward_from": self.rollback["commit"]}),
        ):
            with (
                self.subTest(fields=tuple(change)),
                patch.dict(obj, change),
                patch("uif.rollout.replace_link") as replace,
                self.assertRaises(Hold),
            ):
                rollout(stored, "Correct issue recovery", before_switch=Mock())
            replace.assert_not_called()

    def test_rollout_resumes_older_intent_after_both_pointers_changed(self):
        rollout, _, prepare = self.prepare_rollout()
        with self.assertRaises(SystemExit):
            rollout(self.op, "Correct issue recovery", before_switch=Mock())
        stored = self.journal.active()[0]
        del stored["rollout"]["previous_before"]
        del stored["rollout"]["forward_from"]
        self.journal.save(stored)
        with (
            patch("uif.rollout.replace_link") as replace,
            patch("uif.rollout.sync_install", wraps=sync_install) as synced,
            self.assertRaises(SystemExit) as handoff,
        ):
            rollout(self.journal.active()[0], "Correct issue recovery", before_switch=Mock())
        self.assertEqual(handoff.exception.code, 75)
        synced.assert_called_once_with(self.installs)
        replace.assert_not_called()
        self.assertEqual(prepare.call_count, 2)
        self.assertEqual(self.journal.active()[0]["rollout"]["forward_from"], self.running["commit"])

    def test_rollout_recovery_refuses_unexpected_pointer_changes(self):
        rollout, _, _ = self.prepare_rollout()
        with self.assertRaises(SystemExit):
            rollout(self.op, "Correct issue recovery", before_switch=Mock())
        for name in ("previous", "current"):
            link = self.installs / name
            expected = link.readlink()
            link.unlink()
            link.symlink_to(self.rollback["commit"])
            try:
                with (
                    self.subTest(link=name),
                    patch("uif.rollout.replace_link") as replace,
                    self.assertRaises(Hold),
                ):
                    rollout(self.journal.active()[0], "Correct issue recovery", before_switch=Mock())
                replace.assert_not_called()
                self.assertEqual(link.readlink(), Path(self.rollback["commit"]))
            finally:
                link.unlink()
                link.symlink_to(expected)

    def test_running_successor_requires_durable_pointers_before_acceptance(self):
        rollout = Rollout(self.journal, self.running, None, True)
        self.op.update(paths=["src/uif/engine.py"], stage="destination")
        with (
            patch("uif.rollout.sync_install", side_effect=OSError(errno.EIO, "fixture")),
            patch("uif.rollout.replace_link") as replace,
            self.assertRaises(OSError),
        ):
            rollout(self.op, "Correct issue recovery")
        replace.assert_not_called()
        self.show.assert_not_called()
        self.assertEqual(rollout(self.op, "Correct issue recovery")["commit"], self.running["commit"])

    def test_unloaded_changed_or_wrong_unit(self):
        for key, value in [
            ("MainPID", "0"),
            ("ActiveState", "activating"),
            ("SubState", "dead"),
            ("NeedDaemonReload", "yes"),
            ("DropInPaths", "override.conf"),
            ("FragmentPath", str(self.installs / "previous/uif.service")),
        ]:
            with self.subTest(key=key), patch.dict(self.props, {key: value}), self.assertRaises(Hold):
                self.check()
        self.unit.unlink()
        self.unit.write_text("different unit")
        with self.assertRaises(Hold):
            self.check()

    def test_timeout_fails_closed(self):
        self.show.side_effect = subprocess.TimeoutExpired(["systemctl"], 15)
        with self.assertRaises(Hold):
            self.check()

    def test_requires_merge_tree_identity_and_exact_running_artifact(self):
        for obj, key in [
            (self.op["merged"], "merge_sha"),
            (self.op["merged"], "tree"),
            (self.op["target"], "candidate_tree"),
            (self.running, "uif.pyz"),
            (self.op, "owner"),
            (self.op, "contract"),
        ]:
            with self.subTest(key=key), patch.dict(obj, {key: "wrong"}), self.assertRaises(Hold):
                self.check()
        self.argv[0] = str(self.installs / "previous/uif.pyz")
        with self.assertRaises(Hold):
            self.check()

    def test_binds_both_artifacts_to_persisted_rollout_intent(self):
        for name in ("desired", "previous"):
            with (
                self.subTest(name=name),
                patch.dict(self.op["rollout"][name], {"uif.pyz": "wrong"}),
                self.assertRaises(Hold),
            ):
                self.check()
        del self.op["rollout"]
        with self.assertRaises(Hold):
            self.check()

    def test_fails_on_missing_or_identical_rollback(self):
        previous = self.installs / "previous"
        previous.unlink()
        with self.assertRaises(Hold):
            self.check()
        previous.symlink_to(self.installs / "current")
        with self.assertRaises(Hold):
            self.check()

    def test_rejects_stale_rollback_even_with_matching_file_digest(self):
        directory = self.installs / "previous"
        original = (directory / "uif.pyz").read_bytes()
        (directory / "uif.pyz").write_bytes((self.installs / "current/uif.pyz").read_bytes())
        self.assertNotEqual(original, (directory / "uif.pyz").read_bytes())
        self.rollback["uif.pyz"] = self.running["uif.pyz"]
        (directory / "release.json").write_text(json.dumps(self.rollback))
        with self.assertRaises(Hold):
            self.check()

    def test_rehashes_both_release_directories(self):
        for link in ("current", "previous"):
            for name in ("uif.pyz", "uif.service"):
                path = self.installs / link / name
                original = path.read_bytes()
                path.write_bytes(original + b"changed")
                with self.subTest(link=link, name=name), self.assertRaises(Hold):
                    self.check()
                path.write_bytes(original)

    def test_requires_fresh_scan_and_poll_for_current_startup(self):
        for fields in [{"outcome": "LinearError"}, {"pid": os.getpid() + 1}, {"source": self.rollback}]:
            self.poll(**fields)
            with self.subTest(fields=fields), self.assertRaises(Hold):
                self.check()
        self.poll()
        self.start()
        with self.assertRaises(Hold):
            self.check()
        self.start(os.getpid() + 1)
        self.poll()
        with self.assertRaises(Hold):
            self.check()
        self.start()
        self.poll()
        self.check()
        with patch("uif.deployment.datetime") as clock:
            clock.now.return_value = datetime.now(UTC) + timedelta(minutes=5)
            with self.assertRaises(Hold):
                self.check()
        with self.journal.db:
            self.journal.db.execute("UPDATE activation SET scans=0,last_sync=NULL")
        with self.assertRaises(Hold):
            self.check()

    def test_rollover_preserves_exact_startup_for_existing_observers(self):
        self.journal.event({}, stage="startup", outcome="running", source=self.running,
                           pid=os.getpid(), admission="fenced")
        self.poll()
        proof = self.check()
        latest = self.journal.db.execute(
            "select seq,data from events where json_extract(data,'$.stage')='startup' "
            "order by seq desc limit 1"
        ).fetchone()
        self.roll_event_history()
        retained = self.journal.db.execute(
            "SELECT seq,data,generation FROM events CROSS JOIN activation "
            "WHERE seq>=? AND json_extract(data,'$.stage')='startup' "
            "ORDER BY seq DESC LIMIT 1", (latest[0],)
        ).fetchone()
        self.assertEqual(retained, (*latest, self.journal.generation))
        data = json.loads(retained[1])
        self.assertEqual(data["source"], self.running)
        self.assertEqual(data["admission"], "fenced")
        self.assertEqual(data["pid"], os.getpid())
        self.assertEqual(self.check(), proof)

        recovery = RecoveryHost(self.home)
        manifest = sha256((self.installs / "current/release.json").read_bytes()).hexdigest()
        end = self.journal.db.execute("select max(seq) from events").fetchone()[0]
        state = RecoveryState(
            "fixture", os.getuid(), "fixture-boot", self.running["commit"], manifest,
            self.journal.generation, self.journal.key, end, "active", "running", "a" * 32,
            os.getpid(),
        )
        predecessor = replace_receipt(state, sequence=latest[0] - 1, invocation="b" * 32)
        with (
            patch.object(recovery, "exclusive", return_value=True),
            patch.object(recovery, "_unit", return_value=self.props | {"InvocationID": state.invocation}),
        ):
            self.assertTrue(recovery.successor(predecessor, state))

        history = History(self.home / "history")
        self.assertIn(history.sync(self.root / "state.db"), ("catching_up", "observed"))
        gaps = history.summary()["gaps"]
        self.assertTrue(any(
            gap["kind"] == "journal_missing" and gap["first"] == latest[0] + 2
            and gap["last"] == end - 10_000
            for gap in gaps
        ))

    def test_first_successful_owner_poll_survives_pruning_and_reopen(self):
        self.start()
        self.poll(outcome="LinearError")
        self.journal.event(self.op | {"op": "task"}, stage="poll", outcome="success")
        self.poll()
        first = self.journal.db.execute("select seq,data from events order by seq desc limit 1").fetchone()
        self.poll()
        self.roll_event_history()
        self.journal.close()
        self.journal = Journal(self.root, {})
        self.addCleanup(self.journal.close)
        self.roll_event_history()
        self.assertEqual(self.journal.db.execute(
            "select seq,data from events where seq=?", (first[0],)
        ).fetchone(), first)
        self.start()
        self.assertIsNone(self.journal.db.execute(
            "select seq from events where seq=?", (first[0],)
        ).fetchone())

    def test_failed_poll_outlives_event_burst_and_reopen(self):
        self.poll(outcome="LinearError")
        for _ in range(2):
            self.journal.close()
            self.journal = Journal(self.root, {})
            self.addCleanup(self.journal.close)
            with self.journal.db:
                self.journal.db.executemany(
                    "insert into events(at,op,data) values(?,?,?)",
                    [(stamp(), "other", "{}")] * 10_001,
                )
            self.journal.event({"op": "other"}, stage="build", outcome="confirmed")
            with self.assertRaises(Hold):
                self.check()
            self.assertEqual(self.journal.db.execute(
                "select json_extract(data,'$.outcome') from events where op is null "
                "order by seq desc limit 1"
            ).fetchone(), ("LinearError",))
        self.poll()
        self.check()

    def test_next_standby_retires_old_pin_and_cannot_prove_running(self):
        self.roll_event_history()
        old = self.journal.db.execute("select min(seq) from events").fetchone()[0]
        self.journal.event({}, stage="startup", outcome="standby", source=self.running,
                           pid=os.getpid())
        self.assertIsNone(self.journal.db.execute("select 1 from events where seq=?", (old,)).fetchone())
        self.roll_event_history(pinned=1)
        with self.assertRaises(Hold):
            self.check()
        self.start()
        self.poll()
        self.check()

    def test_missing_startup_stays_unproven_after_rollover(self):
        with self.journal.db:
            self.journal.db.execute("delete from events where json_extract(data,'$.stage')='startup'")
        self.roll_event_history(pinned=0)
        with self.assertRaises(Hold):
            self.check()

    def test_retained_startup_requires_exact_identity_and_fresh_successful_poll(self):
        self.roll_event_history()
        sequence, raw = self.journal.db.execute(
            "select seq,data from events where json_extract(data,'$.stage')='startup'"
        ).fetchone()
        event = json.loads(raw)
        for updates in (
            {"generation": "other"},
            {"outcome": "standby"},
            {"pid": os.getpid() + 1},
            {"source": self.rollback},
        ):
            with self.subTest(updates=updates):
                with self.journal.db:
                    self.journal.db.execute(
                        "update events set data=? where seq=?", (json.dumps(event | updates), sequence)
                    )
                with self.assertRaises(Hold):
                    self.check()
        with self.journal.db:
            self.journal.db.execute("update events set data=? where seq=?", (raw, sequence))
        self.poll(outcome="LinearError")
        with self.assertRaises(Hold):
            self.check()

    def test_opened_existing_journal_finds_pin_once_at_prune(self):
        self.roll_event_history()
        with self.journal.db:
            malformed = self.journal.db.execute(
                "insert into events(at,op,data) values(?,NULL,?)", (stamp(), "malformed")
            ).lastrowid
        self.journal.close()
        self.journal = Journal(self.root, {})
        self.addCleanup(self.journal.close)
        queries = []
        self.journal.db.set_trace_callback(queries.append)
        for _ in range(20):
            self.poll()
        self.assertEqual(sum("case when json_valid(data)" in query for query in queries), 3)
        self.assertEqual(self.journal.db.execute("select count(*) from events").fetchone(), (10_002,))
        with self.journal.db:
            self.journal.db.execute("delete from events where seq=?", (malformed,))
        self.check()
