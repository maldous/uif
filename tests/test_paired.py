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
