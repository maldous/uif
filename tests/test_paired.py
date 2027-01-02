from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from uif.engine import Hold
from uif.ops_bundle import manifest_bytes
from uif.paired import pins, stage_bundle, store
from uif.observer_handoff import render
from test_ops_binding import digest, sampler, target


class PairedTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.before, self.after = "a" * 40, "b" * 40

    def test_copy_has_no_shared_inodes_and_rechecks_the_predecessor(self):
        base = self.root / self.before
        base.mkdir(mode=0o700)
        files = {}
        for path in ("assets/index.html", "site-packages/mock.py"):
            (base / path).parent.mkdir(mode=0o700)
            store(base / path, b"fixture")
            files[path] = {"size": 7, "sha256": digest(b"fixture")}
        data = manifest_bytes(self.before, files)
        store(base / "manifest.json", data)
        pin = digest(data)
        expected = stage_bundle(self.root, self.before, self.after, pin)
        self.assertEqual(expected, digest(manifest_bytes(self.after, files)))
        self.assertEqual(stage_bundle(self.root, self.before, self.after, pin), expected)
        next_path = self.root / self.after / path
        self.assertFalse(next_path.samefile(base / path))
        next_path.write_bytes(b"changed")
        self.assertEqual((base / path).read_bytes(), b"fixture")
        with self.assertRaises(ValueError):
            stage_bundle(self.root, self.before, self.after, pin)

    def test_resume_mixed_pins_and_reverse_without_changing_rights(self):
        def select(a, b):
            pins(self.root, {"commit": a, "uif.pyz": a}, {"commit": b, "uif.pyz": b},
                 a, b, self.root / ("operations-source-" + b))

        a, b = self.before, self.after
        sources = dict(release=a, git=dict(checkout=str(self.root / ("operations-source-" + a))),
                       acceptance=dict(target=dict(revision=a, artifact=a)), expires="unchanged")
        store(self.root / "operations.json", json.dumps(dict(release=b, manifest=b)).encode())
        store(self.root / "operations-remote.json", json.dumps(dict(release=a)).encode())
        store(self.root / "sources.json", json.dumps(sources).encode())
        select(a, b)
        select(a, b)
        select(b, a)
        self.assertEqual(json.loads((self.root / "sources.json").read_bytes()), sources)
        store(self.root / "sources.json", b'{"release":"other"}')
        with self.assertRaises(Hold):
            select(a, b)
        self.assertEqual(json.loads((self.root / "operations.json").read_bytes())["release"], a)

    def test_render_verifies_template_and_rebinds_pid_start_poll(self):
        before, after = target("a", "first"), target("b", "second")
        unit = digest(b"unit")
        observer = (" ".join([self.before, before["artifact"], before["deployment"][4:],
                              "c"*40, "d"*64, "pid==31 seq>=20 seq==20 where seq=22"])).encode()
        sample = sampler(before, observer, 31, unit)
        seed = dict(target=before, tree="c"*40, manifest="d"*64, unit=unit, startup=20, poll=22,
                    pid=31, observer=digest(observer), sampler=digest(sample))
        current = dict(seed, target=after, pid=53, startup=45, poll=48)
        new, bound = render(observer, sample, seed, current)
        self.assertIn(b"pid==53 seq>=45 seq==45 where seq=48", new)
        self.assertIn(sha256(new).hexdigest().encode(), bound)
        with self.assertRaises(Hold):
            render(observer + b"!", sample, seed, current)

    def test_recovery_ignores_intentional_stops_and_unrelated_failures(self):
        from unittest.mock import patch
        from uif import paired_recovery as recovery

        with patch.object(recovery, "manager") as manager, patch.object(recovery, "Journal") as journal:
            for state in ("inactive", "active", "failed"):
                manager.return_value = f"ActiveState={state}\nResult=exit-code"
                recovery.restore()
                journal.assert_not_called()

    def test_recovery_only_for_exhausted_start_limit(self):
        from unittest.mock import patch
        from uif import paired_recovery as recovery

        state = ("ActiveState=failed\nSubState=failed\nResult=start-limit-hit\n"
                 "Job=\nMainPID=0\nControlPID=0\nNeedDaemonReload=no")
        with patch.object(recovery, "manager", return_value=state) as manager:
            self.assertTrue(recovery.failed())
            manager.return_value = state.replace("Job=", "Job=restart")
            self.assertFalse(recovery.failed())

    def test_inverse_defers_then_starts_once_for_original_failure_only(self):
        from unittest.mock import Mock, patch
        from uif import paired_recovery as recovery

        old, new = dict(commit=self.before), dict(commit=self.after, tree="f"*40)
        receipt = dict(automatic=True, operation="original", generation="owner", previous=old,
                       desired=new, forward_from=old["commit"], manifest="d"*64, previous_manifest="c"*64)
        op = dict(stage="destination", op="original", owner="owner", rollout=receipt,
                  target=dict(operation_id="original", candidate_tree=new["tree"]),
                  merged=dict(merge_sha=new["commit"], tree=new["tree"]))
        journal = Mock(generation="owner")
        journal.active.return_value = [op]
        pointers = {"current": new["commit"], "previous": old["commit"]}
        failure = dict(boot="fixture", change=1000000)
        for name, value in dict(
            CONFIG=self.root, configuration=lambda: ({}, None), bind=Mock(), Journal=lambda *args: journal,
            _limit_record=lambda *args: True, failure_identity=lambda: failure.copy(), exclusive=Mock(),
            _journal_custody=lambda j: 1, enrollment=lambda *args: {"recover_failed_start": True},
            release_pointer=lambda root, name: pointers[name], verify_artifacts=Mock(), verify=Mock(),
            pins=Mock(), manager=Mock(),
        ).items():
            self.enterContext(patch.object(recovery, name, value))

        state = ("ActiveState=failed\nSubState=failed\nResult=exit-code\n"
                 "Job=\nMainPID=0\nControlPID=0\nNeedDaemonReload=no")
        starts = []
        def reply(*args):
            if args[0] == "start":
                starts.append(args)
            return "1" * 32 if "InvocationID" in args else state
        recovery.manager.side_effect = reply

        def interrupt(root, name, revision):
            pointers[name] = revision
            raise InterruptedError()

        with patch.object(recovery, "replace_link", side_effect=interrupt), self.assertRaises(InterruptedError):
            recovery.restore()
        with patch("time.monotonic", return_value=300):
            recovery.restore()
            self.assertEqual(starts, [])
        with patch("time.monotonic", return_value=302):
            recovery.restore()
            failure["change"] += 1
            recovery.restore()
        self.assertEqual(starts, [("start", "--no-block", "uif.service")])

    def test_retained_process_result_requires_exact_limit_observation(self):
        import os
        from unittest.mock import patch
        from uif import paired_recovery as recovery

        invocation = "1" * 32
        state = ("ActiveState=failed\nSubState=failed\nResult=exit-code\n"
                 "Job=\nMainPID=0\nControlPID=0\nNeedDaemonReload=no")
        record = dict(_UID=str(os.getuid()), _SYSTEMD_USER_UNIT="init.scope", _COMM="systemd",
                      _SYSTEMD_UNIT=f"user@{os.getuid()}.service", _TRANSPORT="journal",
                      USER_INVOCATION_ID=invocation, USER_UNIT="uif.service",
                      MESSAGE="uif.service: Start request repeated too quickly.",
                      __MONOTONIC_TIMESTAMP="2000010")
        with (patch.object(recovery, "manager") as manager,
              patch.object(recovery.subprocess, "check_output") as journal):
            manager.side_effect = lambda *args: invocation if "InvocationID" in args else state
            self.enterContext(patch.object(recovery, "failure_identity", return_value={"change": 2000000}))
            journal.return_value = json.dumps(record)
            self.assertTrue(recovery.failed())
            for field in record:
                with self.subTest(field=field):
                    journal.return_value = json.dumps(record | {field: "0"})
                    self.assertFalse(recovery.failed())
            journal.return_value = ""
            self.assertFalse(recovery.failed())
            journal.return_value = json.dumps(record)
            manager.side_effect = [state, invocation, "2" * 32]
            self.assertFalse(recovery.failed())

            manager.side_effect = [state, invocation, invocation, state.replace("Job=", "Job=stop")]
            self.assertFalse(recovery.failed())
            manager.side_effect = [state, invocation]
            recovery.failure_identity.side_effect = [{"change": 2000000}, {"change": 2000001}]
            self.assertFalse(recovery.failed())

    def test_replacement_failure_during_limit_check_cannot_authorize_original(self):
        from unittest.mock import patch
        from uif import paired_recovery as recovery

        original = dict(boot="first", change=123)
        for other in (dict(original, change=124), dict(original, boot="second")):
            with (patch.object(recovery, "failure_identity", side_effect=[original, other]),
                  patch.object(recovery, "failed", return_value=True) as check):
                self.assertFalse(recovery._same_failure(original))
                check.assert_called_once_with()
