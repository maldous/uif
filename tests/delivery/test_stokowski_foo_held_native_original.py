"""Retained initial Native placement, including a replaced workspace and stale generation."""
from dataclasses import asdict, replace
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf
from unittest.mock import patch

import test_stokowski_control_stopped_author as stopped
from uif.handoff_store import Hold, decode, digest, wire
from uif.stokowski_cloudflare.ordinary_owner_dispatch import _plan_key
from uif.stokowski_foo_held_journal_readback import (
    bind_foo_held_native_journal_readback, bind_foo_held_journal_readback,
)
from uif.stokowski_writable_author_runtime import author_admission_record


def native_pair(root, test, *, ordinary=False):
    checkout = test.p.approved.checkout
    key = _plan_key('workspace', checkout.plan)
    directory = root / digest(key)
    directory.mkdir(mode=0o700)
    workspace = root / checkout.plan.issue_identifier
    workspace.mkdir(mode=0o700)
    info = workspace.stat()
    replay = workspace / '.git/uif-original-effects'
    replay.mkdir(parents=True, mode=0o700)
    stage = '.uif-workspace-00000000'
    dispatch = {'ordinary-dispatch.original': dict(key=key, preimage_sha256=digest(checkout.preimage())),
                'ordinary-workspace.original': dict(checkout.preimage(), workspace_root=str(root)),
                'ordinary-workspace.prepared': dict(stage=stage, observation=dict(
                    device=info.st_dev, inode=info.st_ino, path=str(root / stage),
                    git_config_sha256='1'*64, prepared_tree_sha256='2'*64))}
    fence = test.held.claim.lease.fence
    if ordinary:
        marker = dict(schema='uif.native-ordinary-start/1', fence=asdict(fence),
                      attempt_id=key['attempt'], state=checkout.plan.stage, run=1)
        suffix = '.ordinary-start'
    else:
        placement = dict(dispatch['ordinary-workspace.prepared']['observation'], path=str(workspace))
        test.retained = replace(test.p.admission, workspace=workspace,
                                workspace_directory=(info.st_dev, info.st_ino), placement_sha256=digest(placement))
        marker = author_admission_record(test.retained, fence, test.baseline)
        suffix = '.author-only-admission'
    for path, records in ((directory, dispatch), (replay, {test.request.request_id + suffix: marker})):
        for name, doc in records.items():
            member = path / name
            member.write_bytes(wire(doc))
            member.chmod(0o600)
    return directory, replay


def spec(directory):
    return dict(path=str(directory), members={member.name: sha256(member.read_bytes()).hexdigest()
                for member in directory.iterdir()})


@skipIf(os.geteuid() == 0, 'Native reads as enrolled UID')
class HeldNativeTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.test = stopped.StoppedAuthorTest()
        self.test.setUp()
        self.addCleanup(self.test.doCleanups)
        self.fence = digest(asdict(self.test.held.claim.lease.fence))

    def observe(self, pair, pin=None, *, generic=False, read=None):
        entry = dict(fence_sha256=pin or self.fence, journal=spec(pair[0]), replay=spec(pair[1]))
        row = dict(schema='uif.foo-held-journal-enrollment/1', installation_sha256='1'*64,
                   owner_uid=os.geteuid(), rows=[entry])
        with patch('uif.stokowski_foo_held_journal_readback.protected_record', return_value=row):
            bindings = dict(enrollment_path=self.root/'enrollment.json', enrollment_sha256=digest(row),
                            installation_sha256='1'*64, verify_owner=lambda: True,
                            verify_installer_exclusion=lambda: True)
            if generic:
                return bind_foo_held_journal_readback(**bindings)()
            return bind_foo_held_native_journal_readback(
                read_retained_admission=read or (lambda *_: self.test.retained), **bindings)()

    def test_generic_reader_and_changed_control_decision_refuse(self):
        pair = native_pair(self.root, self.test)
        with self.assertRaisesRegex(Hold, 'native_admission_reader'):
            self.observe(pair, generic=True)
        reads = iter([self.test.retained, None])
        with self.assertRaisesRegex(Hold, 'original_admission'):
            self.observe(pair, read=lambda *_: next(reads))

    def test_enrolled_hashes_cannot_relabel_an_earlier_fence_or_request(self):
        pair = native_pair(self.root, self.test)
        self.assertEqual(self.observe(pair), ((self.fence, digest(spec(pair[0])), digest(spec(pair[1]))),))
        with self.assertRaisesRegex(Hold, 'original_fence'):
            self.observe(pair, '9'*64)
        marker = next(pair[1].iterdir())
        marker.rename(pair[1] / ('0'*64 + marker.suffix))
        with self.assertRaisesRegex(Hold, 'original_admission'):
            self.observe(pair)

    def test_rehashed_marker_still_requires_exact_retained_control_admission(self):
        pair = native_pair(self.root, self.test)
        marker = next(pair[1].iterdir())
        marker.write_bytes(wire(decode(marker.read_bytes()) | {'admission_sha256': '0'*64}))
        with self.assertRaisesRegex(Hold, 'original_admission'):
            self.observe(pair)
        self.test.retained = None
        with self.assertRaisesRegex(Hold, 'original_control'):
            self.observe(pair)

    def test_old_placement_rejected_even_with_identical_member_bytes(self):
        pair = native_pair(self.root, self.test)
        path = pair[1].parents[1]
        old = path.rename(self.root / 'prior')
        path.mkdir(mode=0o700)
        (old / '.git').rename(path / '.git')
        with self.assertRaisesRegex(Hold, 'original_placement'):
            self.observe(pair)

    def test_ordinary_attempt_and_dispatch_preimage_are_checked(self):
        pair = native_pair(self.root, self.test, ordinary=True)
        self.assertEqual(self.observe(pair)[0][0], self.fence)
        marker = next(pair[1].iterdir())
        raw = marker.read_bytes()
        marker.write_bytes(raw.replace(self.test.first.attempt_id.encode(), b'another'))
        with self.assertRaisesRegex(Hold, 'original_start'):
            self.observe(pair)
        marker.write_bytes(raw)
        record = pair[0] / 'ordinary-workspace.original'
        record.write_bytes(record.read_bytes().replace(b'f'*64, b'0'*64))
        with self.assertRaisesRegex(Hold, 'original_dispatch'):
            self.observe(pair)
