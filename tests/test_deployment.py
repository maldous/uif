"""Temporary installations and an isolated journal. Never invoke systemctl."""

import errno
import json
import os
import subprocess
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from io import StringIO
from pathlib import Path
from unittest.mock import Mock, patch

from uif.deployment import verify_service
from uif.engine import Hold, Journal, stamp
from uif.rollout import Rollout, replace_link, sync_install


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
        self.op.update(
            id="fixture-issue",
            op="fixture-operation",
            stage="destination",
            paths=["src/uif/engine.py"],
            merged={"merge_sha": desired["commit"], "tree": desired["tree"]},
            target={
                "repository": "fixture/repo",
                "base_branch": "develop",
                "candidate_sha": "a" * 40,
                "base_sha": "b" * 40,
                "candidate_tree": desired["tree"],
            },
            checks={"candidate_sha": "a" * 40, "base_sha": "b" * 40, "checks": [1, 2]},
        )
        with self.journal.db:
            self.journal.db.execute(
                "INSERT INTO operations VALUES (?, ?, ?)",
                (self.op["id"], self.op["stage"], json.dumps(self.op)),
            )
        publisher = Mock(stopping=None)
        publisher.base_tip.return_value = desired["commit"]
        rollout = Rollout(self.journal, self.running, publisher, True)
        prepare = self.enterContext(patch.object(rollout, "prepare", return_value=desired))
        return rollout, desired, prepare

    def test_release_requires_authority_before_each_pointer_and_after_interruption(self):
        rollout, desired, prepare = self.prepare_rollout()
        current = self.installs / "current"
        previous = self.installs / "previous"
        with self.assertRaises(Hold):
            rollout(self.op, "Correct issue recovery")
        self.assertEqual(previous.resolve().name, self.rollback["commit"])
        self.assertEqual(current.resolve().name, self.running["commit"])
        check = Mock(side_effect=[None, Hold("revoked")])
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
        with patch("uif.rollout.sync_install", wraps=sync_install) as synced:
            with self.assertRaises(SystemExit) as handoff:
                rollout(self.op, "Correct issue recovery", before_switch=lambda: None)
        self.assertEqual(handoff.exception.code, 75)
        self.assertEqual(synced.call_count, 2)
        prepare.assert_called_once()
        self.assertEqual((self.installs / "current").resolve(), self.installs / desired["commit"])
        self.assertEqual((self.installs / "previous").resolve(), self.installs / self.running["commit"])
        stored = self.journal.active()[0]
        self.assertEqual(stored["rollout"]["desired"], desired)
        self.assertEqual(stored["rollout"]["previous_before"], self.rollback["commit"])
        self.assertEqual(stored["stage"], "destination")
        self.assertNotIn("proof", stored)

    def assert_rollout_recovers_fsync_failure(self, failed_link):
        rollout, desired, prepare = self.prepare_rollout()
        current = self.installs / "current"
        previous = self.installs / "previous"
        switched = failed_link == "current"

        def fail_after_replace(root):
            if not switched or current.resolve().name == desired["commit"]:
                raise OSError(errno.EIO, "fixture directory fsync failed")
            sync_install(root)

        with patch("uif.rollout.sync_install", side_effect=fail_after_replace):
            with self.assertRaises(OSError) as failed:
                rollout(self.journal.active()[0], "Correct issue recovery", before_switch=lambda: None)
        self.assertEqual(failed.exception.errno, errno.EIO)
        intent = self.journal.active()[0]["rollout"]
        self.assertEqual(previous.resolve().name, self.running["commit"])
        self.assertEqual(
            current.resolve().name, desired["commit"] if switched else self.running["commit"]
        )

        if switched:
            # The pointer already changed, but a second sync failure still
            # cannot authorize handing off to the successor.
            with (
                patch("uif.rollout.replace_link") as replace,
                patch("uif.rollout.sync_install", side_effect=OSError(errno.EIO, "fixture")),
                self.assertRaises(OSError),
            ):
                rollout(self.journal.active()[0], "Correct issue recovery", before_switch=lambda: None)
            replace.assert_not_called()

        with (
            patch("uif.rollout.replace_link", wraps=replace_link) as replace,
            patch("uif.rollout.sync_install", wraps=sync_install) as synced,
            self.assertRaises(SystemExit) as handoff,
        ):
            rollout(self.journal.active()[0], "Correct issue recovery", before_switch=lambda: None)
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

    def test_rollout_recovery_holds_changed_base_artifact_or_intent(self):
        rollout, _, _ = self.prepare_rollout()
        with self.assertRaises(SystemExit):
            rollout(self.op, "Correct issue recovery", before_switch=lambda: None)
        stored = self.journal.active()[0]
        with (
            patch.object(rollout.pub.base_tip, "return_value", self.rollback["commit"]),
            patch("uif.rollout.replace_link") as replace,
            self.assertRaises(Hold),
        ):
            rollout(stored, "Correct issue recovery", before_switch=lambda: None)
        replace.assert_not_called()

        for obj, change in (
            (stored["rollout"]["desired"], {"uif.pyz": "wrong"}),
            (stored["rollout"], {"previous": self.rollback}),
        ):
            with (
                self.subTest(fields=tuple(change)),
                patch.dict(obj, change),
                patch("uif.rollout.replace_link") as replace,
                self.assertRaises(Hold),
            ):
                rollout(stored, "Correct issue recovery", before_switch=lambda: None)
            replace.assert_not_called()

    def test_rollout_resumes_older_intent_after_both_pointers_changed(self):
        rollout, _, prepare = self.prepare_rollout()
        with self.assertRaises(SystemExit):
            rollout(self.op, "Correct issue recovery", before_switch=lambda: None)
        stored = self.journal.active()[0]
        del stored["rollout"]["previous_before"]
        self.journal.save(stored)
        with (
            patch("uif.rollout.replace_link") as replace,
            patch("uif.rollout.sync_install", wraps=sync_install) as synced,
            self.assertRaises(SystemExit) as handoff,
        ):
            rollout(self.journal.active()[0], "Correct issue recovery", before_switch=lambda: None)
        self.assertEqual(handoff.exception.code, 75)
        synced.assert_called_once_with(self.installs)
        replace.assert_not_called()
        prepare.assert_called_once()

    def test_rollout_recovery_refuses_unexpected_pointer_changes(self):
        rollout, _, _ = self.prepare_rollout()
        with self.assertRaises(SystemExit):
            rollout(self.op, "Correct issue recovery", before_switch=lambda: None)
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
                    rollout(self.journal.active()[0], "Correct issue recovery", before_switch=lambda: None)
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
