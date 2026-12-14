"""Offline direct-original checks; no service commands or external requests."""
from dataclasses import asdict, replace
from hashlib import sha256
import importlib.util
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import sys

from uif.handoff_store import Hold, digest, wire
from uif.effect_authority import ClaimFence, Scope, SourcePin
from uif.quota_handoff import LinearKey

_PATH = Path(__file__).resolve().parents[2] / 'tools/delivery/read_foo_bootstrap_settlements.py'
_SPEC = importlib.util.spec_from_file_location('bootstrap_settlements', _PATH)
reader = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = reader
_SPEC.loader.exec_module(reader)


class SuppressedReportsTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.workspace = self.root / 'UIF-1'
        self.journal = self.workspace / '.git/uif-original-effects'
        self.journal.mkdir(parents=True)
        (self.workspace / '.stokowski').mkdir()
        self.fence = ClaimFence(Scope('repo', LinearKey(*(f'00000000-0000-4000-8000-{n:012d}'
            for n in (1, 2, 3)))), SourcePin('maldous/uif','develop','1'*40,'2'*40,'3'*40),
            'owner',1,1,'lease','authority','a'*64,'b'*64)
        self.lease = reader.SuppressedReportLease(self.fence, 'attempt-1', 'c'*64, 'd'*64)
        self.leases = (self.lease,)
        self.record = dict(issue_id=self.fence.scope.key.issue_id, identifier='UIF-1',
            state='investigate', attempt=None, session_id='attempt-1', scope_sha256='c'*64,
            kind='worker', phase='report-unknown', original_status='succeeded', report_posted=False,
            no_write_report_suppressed=True, publication_event=None, result_text='exact result', run=1)
        self.settlement = self.workspace / '.stokowski/settlement.json'
        self.settlement.write_bytes(wire(self.record))
        info = self.workspace.stat()
        self.rows = (dict(project='UIF', issue_id=self.fence.scope.key.issue_id, issue_identifier='UIF-1',
            state_name='investigate', attempt=None, session_id='attempt-1', status='settling',
            settlement_sha256=sha256(self.settlement.read_bytes()).hexdigest(),
            workspace_sha256=digest(dict(path=str(self.workspace),device=info.st_dev,inode=info.st_ino))),)
        self.original = digest(dict(kind='uif.native-codex-turn/1', issue_id=self.fence.scope.key.issue_id,
                                    attempt_id='attempt-1'))
        intent = wire(dict(schema='uif.native-codex-intent/1', fence=asdict(self.fence),
            attempt_id='attempt-1', original_id=self.original, route={'kind':'stock-codex'}))
        (self.journal / (self.original + '.codex-intent')).write_bytes(intent)
        (self.journal / (self.original + '.codex-result')).write_bytes(wire(dict(
            schema='uif.native-codex-result/1', intent_sha256=sha256(intent).hexdigest(),
            status='succeeded', result_text='exact result')))
        self.config = dict(schema='uif.foo-configured-normal-launcher/1',
                           stock=dict(uid=os.getuid(),workspace_root=str(self.root)))
        self.profile_patch = patch.object(reader, 'protected_record', return_value=self.config)
        self.profile_patch.start()
        self.addCleanup(self.profile_patch.stop)
        self.workspace.chmod(0o700)
        for leaf in self.workspace.rglob('*'):
            leaf.chmod(0o700 if leaf.is_dir() else 0o600)
        self.scope = lambda: True

    def bind(self):
        return reader.bind_foo_bootstrap_settlements(read_verified_capture=lambda:self.rows,
            read_verified_leases=lambda:self.leases, service_config_path=self.root/'profile.json',
            service_config_sha256=digest(self.config), verify_scope=lambda:self.scope())

    def update_record(self, **changes):
        self.record.update(changes)
        self.settlement.write_bytes(wire(self.record))
        self.rows = (dict(self.rows[0],settlement_sha256=sha256(self.settlement.read_bytes()).hexdigest()),)

    def test_exact_suppressed_report_metadata_only_and_repeatable(self):
        first = self.bind()()
        self.assertEqual(first, self.bind()())
        self.assertEqual(first['rows'][0]['report_disposition'], 'suppressed')
        self.assertNotIn('exact result', repr(first))
        self.assertNotIn('active_writes', first)

    def test_report_original_present_refuses(self):
        report = digest(dict(attempt='attempt-1', slot='_publish_run_report', kind='comment',
                             issue=self.fence.scope.key.issue_id)) + '.linear'
        (self.journal/report).write_bytes(b'original')
        with self.assertRaisesRegex(Hold, 'report_original_exists'):
            self.bind()()

    def test_suppression_and_identity_required(self):
        for changes in ({'no_write_report_suppressed':False}, {'expected_report_body':'body'},
                        {'attempted':True}, {'report_posted':True}, {'scope_sha256':'e'*64},
                        {'post_disposition':{}}, {'publication_event':'complete'}, {'run':True}):
            with self.subTest(changes=changes):
                before = self.record.copy()
                self.update_record(**changes)
                with self.assertRaises(Hold): self.bind()()
                self.record = before
                self.update_record()

    def test_missing_or_wrong_provider_result_refuses(self):
        result = self.journal/(self.original+'.codex-result')
        result.unlink()
        with self.assertRaisesRegex(Hold, 'provider_original'): self.bind()()
        result.write_bytes(wire(dict(schema='uif.native-codex-result/1',intent_sha256='a'*64,
                                    status='succeeded',result_text='exact result')))
        result.chmod(0o600)
        with self.assertRaisesRegex(Hold, 'original_result'): self.bind()()

    def test_capture_hash_and_workspace_pin_required(self):
        for key in ('settlement_sha256','workspace_sha256'):
            with self.subTest(key=key):
                before=self.rows
                self.rows=(dict(self.rows[0],**{key:'e'*64}),)
                with self.assertRaises(Hold): self.bind()()
                self.rows=before

    def test_lease_misbinding_and_subset_refuse(self):
        self.leases=(replace(self.lease,attempt_id='other'),)
        with self.assertRaises(Hold): self.bind()()
        self.leases=()
        with self.assertRaises(Hold): self.bind()()

    def test_exclusion_and_input_changes_refuse(self):
        calls=[]
        def scope():
            calls.append(1)
            return len(calls)==1
        self.scope=scope
        with self.assertRaisesRegex(Hold, 'scope'): self.bind()()

    def test_symlink_and_hardlink_originals_refuse(self):
        leaf=self.journal/'unexpected'
        leaf.symlink_to(self.settlement)
        with self.assertRaises(Hold): self.bind()()
        leaf.unlink()
        os.link(self.settlement,leaf)
        with self.assertRaisesRegex(Hold, 'file'): self.bind()()

    def test_production_directory_custody_rejects_writable(self):
        self.root.chmod(0o777)
        with self.assertRaisesRegex(Hold,'directory'): self.bind()()

    def test_changed_journal_between_samples_refuses(self):
        calls = []
        def scope():
            calls.append(1)
            if len(calls) == 2:
                leaf = self.journal / 'new-original'
                leaf.write_bytes(b'new')
                leaf.chmod(0o600)
            return True
        self.scope = scope
        with self.assertRaisesRegex(Hold, 'changed'): self.bind()()

    def test_changed_capture_callback_refuses(self):
        calls = []
        def scope():
            calls.append(1)
            if len(calls) == 2:
                self.rows[0]['settlement_sha256'] = 'e' * 64
            return True
        self.scope = scope
        with self.assertRaises(Hold): self.bind()()

    def test_profile_pin_and_symlink_workspace_refuse(self):
        read = self.bind()
        self.config['stock']['workspace_root'] = '/other'
        with self.assertRaisesRegex(Hold, 'config'): read()
        self.config['stock']['workspace_root'] = str(self.root)
        old = self.root / 'old'
        self.workspace.rename(old)
        self.workspace.symlink_to(old, target_is_directory=True)
        with self.assertRaisesRegex(Hold, 'directory'): self.bind()()
