from dataclasses import asdict, replace
from hashlib import sha256
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase, skipUnless
from unittest.mock import patch

from uif.effect_authority import SourcePin
from uif.handoff_store import Hold, digest, wire
from uif.stokowski_cloudflare.ordinary_foo_native_host_binding import _record_name
from uif.stokowski_cloudflare.ordinary_standing_source import SourceAuthority
from uif.stokowski_cloudflare.remote_authority import protected_record
from uif.stokowski_foo_enrolled_source_refresh import ApprovedFooSourceRefresh, bind_foo_enrolled_source_refresh
from uif.stokowski_foo_refill import ReleasedTerminal
from uif.stokowski_native_terminal_settlement import NativeTerminalOriginal, NativeTerminalReceipt


@skipUnless(os.geteuid() == 0, "requires the protected owner fixture")
class EnrolledSourceRefreshTest(IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory(dir="/var/lib")))
        self.remote, self.checkout, self.records, self.selected = (
            self.root / name for name in ("origin", "checkout", "records", "selected"))
        self.records.mkdir(mode=0o700)
        self.selected.mkdir(mode=0o700)
        self.git("init", "--bare", "--initial-branch=develop", str(self.remote))
        self.git("clone", str(self.remote), str(self.checkout))
        first = self.next_source("first")
        self.pointer = self.selected / "UIF.json"
        self.pointer.write_bytes(wire(dict(schema="uif.ordinary-standing-source/1", project="UIF",
                                           source=asdict(first))))
        self.pointer.chmod(0o440)
        terminal = NativeTerminalOriginal("UIF", "first", "UIF-1", 1, "a"*64,
            "maldous/uif", "b"*40, "c"*32, "d"*64, "e"*64, "comment", "Done")
        self.witness = ReleasedTerminal(terminal, NativeTerminalReceipt(
            terminal.operation, digest(asdict(terminal)), "applied", "f"*64), "1"*64)
        self.approvals = {}

    @staticmethod
    def git(*args):
        env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null",
                   GIT_ALLOW_PROTOCOL="file", GIT_TERMINAL_PROMPT="0")
        return subprocess.run(["git", *args], env=env, check=True, capture_output=True,
                              text=True, timeout=10).stdout.strip()

    def next_source(self, content):
        (self.checkout / "fixture.txt").write_text(content)
        git = lambda *a: self.git("-C", str(self.checkout), *a)
        git("add", "fixture.txt")
        git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
            "commit", "-m", content)
        git("push", "origin", "HEAD:refs/heads/develop")
        head, tree = git("rev-parse", "HEAD"), git("rev-parse", "HEAD^{tree}")
        source = SourcePin("maldous/uif", "develop", head, head, tree)
        bundle = self.records / (head + ".bundle")
        git("bundle", "create", str(bundle), "refs/heads/develop")
        record = self.records / _record_name(source)
        record.write_bytes(wire(dict(source=asdict(source), current_develop=head,
            bundle=str(bundle), bundle_sha256=sha256(bundle.read_bytes()).hexdigest(),
            project_root=str(self.checkout))))
        record.chmod(0o440)
        return source

    def bind(self):
        return bind_foo_enrolled_source_refresh(project="UIF", authority=SourceAuthority("maldous/uif"),
            source_root=self.selected, source_records=self.records, publication_journal=self.root / "publication",
            refresh_journal=self.root / "refresh", read_approval=self.approvals.get)

    def approve(self, source, witness=None):
        witness = witness or self.witness
        self.approvals[witness.operation] = ApprovedFooSourceRefresh(witness.operation, witness.release_sha256,
            digest(protected_record(self.pointer)), source)

    async def test_verified_bundle_and_current_git_ref_reach_real_standing_source(self):
        refresh, observe, select = self.bind()
        second = self.next_source("second")
        self.assertIsNone(await refresh(self.witness))
        self.approve(second)
        self.assertEqual((await refresh(self.witness)).source, second)
        self.assertEqual((await select("UIF")).current_develop, second.base)
        before = self.pointer.stat().st_ino
        self.assertEqual((await self.bind()[1](self.witness.operation)).source, second)
        self.assertEqual(self.pointer.stat().st_ino, before)
        third = self.next_source("third")
        with self.assertRaises(Hold):
            await observe(self.witness.operation)
        later = replace(self.witness.original, issue_id="unrelated")
        second_release = ReleasedTerminal(later, NativeTerminalReceipt(later.operation, digest(asdict(later)),
            "applied", "d"*64), "e"*64)
        self.approve(third, second_release)
        self.assertEqual((await refresh(second_release)).source, third)

    async def test_advanced_git_ref_cannot_publish_stale_approval(self):
        second = self.next_source("second")
        self.approve(second)
        self.next_source("third")
        before = self.pointer.read_bytes()
        with self.assertRaisesRegex(Hold, "remote_changed"):
            await self.bind()[0](self.witness)
        self.assertEqual(self.pointer.read_bytes(), before)

    async def test_restart_completes_exact_refresh_after_failure_before_replace(self):
        second = self.next_source("second")
        self.approve(second)
        before = self.pointer.read_bytes()
        with patch("uif.stokowski_foo_standing_source_publish.os.replace",
                   side_effect=OSError("crash before pointer replacement")):
            with self.assertRaises(OSError):
                await self.bind()[0](self.witness)
        self.assertEqual(self.pointer.read_bytes(), before)
        refresh, observe, _ = self.bind()
        self.assertIsNone(await observe(self.witness.operation))
        receipt = await refresh(self.witness)
        self.assertEqual(receipt.source, second)
        pointer_inode = self.pointer.stat().st_ino
        self.assertEqual(await refresh(self.witness), receipt)
        self.assertEqual(self.pointer.stat().st_ino, pointer_inode)
