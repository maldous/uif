"""Temporary installations and an isolated journal. Never invoke systemctl."""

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
from unittest.mock import patch

from uif.deployment import verify_service
from uif.engine import Hold, Journal, stamp
from uif.rollout import Rollout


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
