from dataclasses import asdict
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from uif.effect_authority import AuthorityIdentity, ClaimFence, Lease, Scope, SourcePin
from uif.handoff_store import Hold, digest, wire
from uif.provider_pool import ProviderRoute
from uif.quota_handoff import LinearKey
from uif.stokowski_author_terminal_proof import observe_author_candidate, read_author_terminal_proof
from uif.stokowski_cloudflare.native_composition import _preserve
from uif.stokowski_cloudflare.remote_authority import NativeAssignment
from uif.stokowski_cloudflare.shared_admission import NativeClaim
from uif.stokowski_native_author_receipt import (
    _filesystem_state, encode_native_author_receipt, NativeAuthorReceipt,
)
from uif.stokowski_writable_native_admission import WritableNativeAuthorAdmission


class AuthorTerminalProofTest(unittest.TestCase):
    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.workspace).decode().strip()

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.workspace = Path(tmp.name)
        self.git("init", "-b", "develop")
        self.git("config", "user.name", "Proof Fixture")
        self.git("config", "user.email", "proof@example.invalid")
        self.owned = self.workspace / "owned.py"
        self.other = self.workspace / "other.py"
        self.owned.write_text("before")
        self.other.write_text("initial")
        (self.workspace / ".gitignore").write_text("ignored.tmp\n")
        self.git("add", ".")
        self.git("commit", "-m", "base")
        head = self.git("rev-parse", "HEAD")
        identity = AuthorityIdentity("authority", "a" * 64, "b" * 64, "native")
        issue_id = "00000000-0000-4000-8000-000000000042"
        key = LinearKey("670a0a00-5534-469a-86d8-ed1077cd0000",
                        "ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0", issue_id)
        scope = Scope("1447590493", key)
        source = SourcePin("maldous/uif", "develop", "b" * 40, head, self.git("rev-parse", "HEAD^{tree}"))
        fence = ClaimFence(scope, source, identity.session_id, 4, 1, "lease", identity.authority_id,
                           identity.deployment_sha256, identity.policy_sha256)
        self.claim = NativeClaim("UIF", "opaque-attempt", Lease(fence, 1100))
        grant = NativeAssignment(scope, source, "c" * 64, "d" * 64, 4,
                                 (self.claim.attempt_id,), expected_grant_sha256="e" * 64)
        st = self.workspace.stat()
        directory = st.st_dev, st.st_ino
        self.admission = WritableNativeAuthorAdmission("UIF", "UIF-42", grant, self.workspace,
                                                        directory, ("owned.py",), "f" * 64)
        self.route = ProviderRoute("exact", "codex", "codex", "writer", "1" * 64, "2" * 64, "3" * 64,
                                   "4" * 64, key.workspace_id, key.project_id, source.repository,
                                   frozenset({"author"}))
        before = _filesystem_state(self.workspace, directory, "owned.py", 1024)
        self.owned.write_text("author change")
        after = _filesystem_state(self.workspace, directory, "owned.py", 1024)
        self.receipt = NativeAuthorReceipt(issue_id, "UIF-42", grant.scope_sha256, "investigate", "author",
                                           3, 0, "0" * 32, self.route.route_id, self.route.client,
                                           self.route.model, "session", self.route, "0" * 32, head,
                                           directory, (before,), (after,), 1024, True, True)
        self.request_id = grant.claim(identity).request_id
        self.file = self.workspace / ".git/uif-original-effects"

    def snapshot(self):
        return observe_author_candidate(self.workspace, self.receipt, expected_tree=self.admission.assignment.source.tree)

    def retain(self):
        original = {"schema": "uif.native-author-only-terminal/1", "attempt_id": self.claim.attempt_id,
                    "fence": asdict(self.claim.lease.fence), "workspace": str(self.workspace), "successor": None,
                    "candidate_sha256": self.snapshot(),
                    "provider_receipt": {"route_id": self.route.route_id, "client": self.route.client,
                        "role": "author", "model": self.route.model, "invocation": self.receipt.invocation,
                        "session_id": self.receipt.session_id,
                        "author_workspace_receipt": encode_native_author_receipt(self.receipt).decode()}}
        self.saved = _preserve(self.file, self.request_id + ".author-only-terminal", wire(original))
        return original

    def read(self, original, *, reader=None):
        return read_author_terminal_proof(
            self.admission, self.claim, self.request_id, digest(original),
            resolve_terminal_route=lambda *_: self.route,
            read_current_claim=reader or (lambda _: self.claim),
        )

    def test_exact_worktree_and_retained_terminal(self):
        original = self.retain()
        self.assertEqual(self.read(original), original["candidate_sha256"])
        self.assertEqual(self.git("status", "--porcelain"), "M owned.py")

    def test_unapproved_tracked_untracked_and_ignored_edits_fail(self):
        self.other.write_text("not approved")
        with self.assertRaisesRegex(Hold, "unapproved"):
            self.snapshot()
        self.other.write_text("initial")
        for name in ("untracked.tmp", "ignored.tmp"):
            extra = self.workspace / name
            extra.write_text("not approved")
            with self.assertRaisesRegex(Hold, "unapproved"):
                self.snapshot()
            extra.unlink()

    def test_exact_postimage_is_required_on_readback(self):
        original = self.retain()
        self.owned.write_text("changed after retention")
        with self.assertRaisesRegex(Hold, "postimage"):
            self.read(original)

    def test_staged_or_index_hidden_changes_fail(self):
        self.git("add", "owned.py")
        with self.assertRaisesRegex(Hold, "staged"):
            self.snapshot()
        self.git("reset", "HEAD", "--", "owned.py")
        self.git("update-index", "--assume-unchanged", "other.py")
        with self.assertRaisesRegex(Hold, "index_flags"):
            self.snapshot()

    def test_worktree_ignores_only_the_untracked_native_settlement_sidecar(self):
        before = self.snapshot()
        sidecar = self.workspace / ".stokowski"
        sidecar.mkdir()
        (sidecar / "settlement.json").write_text("{}")
        self.assertEqual(self.snapshot(), before)
        (sidecar / "scratch").write_text("unapproved")
        with self.assertRaisesRegex(Hold, "unapproved"):
            self.snapshot()

    def test_wrong_original_link_and_changed_fence_fail(self):
        original = self.retain()
        with self.assertRaisesRegex(Hold, "claim_request"):
            read_author_terminal_proof(
                self.admission, self.claim, "d" * 64, digest(original),
                resolve_terminal_route=lambda *_: self.route, read_current_claim=lambda _: self.claim,
            )
        with self.assertRaisesRegex(Hold, "original_binding"):
            self.read({**original, "successor": "review"})
        claims = iter((self.claim, None))
        with self.assertRaisesRegex(Hold, "proof_changed"):
            self.read(original, reader=lambda _: next(claims))
        moved = self.saved.with_suffix(".moved")
        self.saved.rename(moved)
        self.saved.symlink_to(moved)
        with self.assertRaises(OSError):
            self.read(original)
