from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import os
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from uif.handoff_store import Hold
from uif.stokowski_foo_checkout_export import bind_foo_checkout_export
from uif.stokowski_foo_refill import ReleasedPublication


@skipUnless(os.geteuid() > 0, "checkout owner must not be root")
class CheckoutExport(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.checkout = self.root / "origin"
        self.scratch = self.root / "scratch"
        self.scratch.mkdir(mode=0o700)
        self.git("init", "--initial-branch=develop", str(self.checkout), outside=True)
        self.merge = self.commit("published")
        self.tip = self.commit("successor")
        self.witness = ReleasedPublication("UIF", "maldous/uif", "1"*64, "2"*64, self.merge)

    def git(self, *args, outside=False):
        prefix = [] if outside else ["-C", str(self.checkout)]
        return subprocess.check_output(["/usr/bin/git", *prefix, *args],
            text=True, stderr=subprocess.DEVNULL, timeout=10).strip()

    def commit(self, content):
        (self.checkout / "data").write_text(content)
        self.git("add", "data")
        self.git("-c", "user.name=test", "-c", "user.email=test@example.invalid", "commit", "-m", content)
        return self.git("rev-parse", "HEAD")

    def export(self, release, observe):
        exporter = bind_foo_checkout_export(checkout_uid=os.geteuid(), scratch=self.scratch,
                                            observe_released=observe)
        real_run = subprocess.run
        calls = []

        def git(args, **kwargs):
            calls.append(args)
            url = "https://github.com/maldous/uif.git"
            if url in args:
                self.assertNotIn("GIT_CONFIG_COUNT", kwargs["env"])
                args = [str(self.checkout) if element == url else element for element in args]
                kwargs["env"] = {**kwargs["env"], "GIT_ALLOW_PROTOCOL": "file"}
            return real_run(args, **kwargs)

        with patch("uif.stokowski_foo_checkout_export.subprocess.run", side_effect=git):
            data = exporter(release)
        self.assertTrue(any("merge-base" in args and release.verified_merge in args for args in calls))
        self.assertEqual(list(self.scratch.iterdir()), [])
        return data

    def test_reads_verified_ancestor_and_current_bundle_without_mutating_origin(self):
        observed = Mock(return_value=self.witness)
        exported = self.export(self.witness, observed)
        self.assertEqual(exported.source.base, self.tip)
        self.assertEqual(exported.source.tree, self.git("rev-parse", "HEAD^{tree}"))
        self.assertEqual(exported.bundle_sha256, sha256(exported.bundle).hexdigest())
        self.assertEqual(self.git("rev-parse", "HEAD"), self.tip)
        self.assertEqual(observed.call_count, 2)

    def test_unrelated_or_changed_original_never_returns_an_export(self):
        unrelated = replace(self.witness, verified_merge="a"*40)
        with self.assertRaises(subprocess.CalledProcessError):
            self.export(unrelated, Mock(return_value=unrelated))
        with self.assertRaisesRegex(Hold, "export_changed"):
            self.export(self.witness, Mock(side_effect=(self.witness, None)))
        with self.assertRaisesRegex(Hold, "export_release"):
            self.export(replace(self.witness, verified_merge=None), Mock())
