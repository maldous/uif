"""Offline first-maintenance comparisons. No real service or enrollment."""
from copy import deepcopy
from pathlib import Path
from dataclasses import replace
from functools import partial
from unittest import TestCase
from unittest.mock import Mock

from tests.delivery.test_render_foo_source_maintenance import source_maintenance_inputs
from tools.delivery.audit_foo_source_maintenance import MaintenanceObservation, audit_first_maintenance
from uif.stokowski_foo_held_cutover import HeldOverlayIntent
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from tools.delivery.render_foo_source_maintenance import render_source_maintenance
from uif.effect_authority import SourcePin
from uif.handoff_store import Hold, decode, digest, wire
from uif.stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinarySource
from uif.stokowski_cloudflare.ordinary_standing_source import MAINTENANCE_SCHEMA
from uif.stokowski_foo_successor_baseline import _ROOTS, _record


class FirstMaintenanceComparison(TestCase):
    def setUp(self):
        inputs = source_maintenance_inputs()
        owner, approval = inputs['owner'], inputs['approval']
        paths = {k:Path(v) for k,v in inputs['paths'].items()}
        intent = HeldOverlayIntent(owner['installation_sha256'],'2'*64,owner['physical_release_sha256'],
            'a'*32,owner['writer_barrier']['operation_sha256'],'5'*64,'6'*64)
        pin = digest(approval)
        approved = lambda request, row: request['approval_sha256'] == pin == digest(row)
        packet = render_source_maintenance(**inputs, verify_approved_input=approved)
        roots = {n:Path('/inventory')/n for n in _ROOTS}
        roots['native-source'] = paths['selected'].parent
        rows = {n:[['dir','.',1,i,0,0,0o40755]] for i,n in enumerate(sorted(roots),1)}
        def member(name, inode, content):
            from hashlib import sha256
            return ['file',paths[name].name,1,inode,0,0,0o100444,1,len(content),10,10,
                    sha256(content).hexdigest()]
        rows['native-source'].extend([member('selected',21,wire(inputs['selected'])),
            member('candidate_record',22,wire(inputs['candidate_record'])),
            member('bundle',23,inputs['bundle'])])
        self.snapshot = dict(roots=rows,markers={'UIF-1':'no-git-directory'})
        baseline = _record(snapshot=self.snapshot, roots=roots, workspace_root=Path('/workspace'), intent=intent)
        op = approval['operation']
        pointer = dict(schema=MAINTENANCE_SCHEMA, project='UIF', operation=op, source=approval['source'],
            bundle_sha256=approval['bundle_sha256'], approval_sha256=pin)
        self.entries = rows['native-source']
        self.entries[1] = member('selected',24,wire(pointer))
        self.records = {Path(path):decode(packet['documents'][key]) for key,path in packet['paths'].items()}
        self.receipt = paths['maintenance_journal']/(op+'.receipt')
        self.records.update({
            paths['selected']:pointer, paths['first_original']:inputs['first_original'],
            paths['candidate_record']:inputs['candidate_record'],
            paths['maintenance_journal']/(op+'.intent'):dict(record=pointer,
                previous_sha256=inputs['selected_sha256']),
            self.receipt:dict(schema='uif.foo-source-maintenance-receipt/1', operation=op,
                selected_sha256=digest(pointer),approval_sha256=pin),
        })
        source = SourcePin(**pointer['source'])
        self.native = CurrentOrdinarySource(source,source.base,paths['bundle'],pointer['bundle_sha256'])
        current = digest(self.snapshot)
        self.observation = MaintenanceObservation('1'*64,ControlProcessIdentity(1,'a'*32),
            ControlProcessIdentity(2,'b'*32),ControlProcessIdentity(3,'c'*32),'2'*64,'3'*64,
            digest(dict(status='verified_only',operation=op)),
            digest(dict(status='applied',receipt=self.records[self.receipt])),
            intent.custody_sha256,intent.custody_sha256)
        self.args = dict(inputs=inputs, verify_approved_input=approved, baseline=baseline,
            baseline_sha256=digest(baseline), intent=intent, read_original=self.records.get,
            read_snapshot=lambda:deepcopy(self.snapshot), read_native_selected=lambda _:self.native,
            verify_transition=lambda proof: replace(self.observation,comparison_sha256=digest(proof))
                if proof['snapshot_sha256'] == current and proof['enrollment'] == packet['sha256'] else None)

    def test_separate_observation_preserves_the_baseline(self):
        proof = audit_first_maintenance(**self.args)
        self.assertEqual((proof['original'][3],proof['replacement'][3]), (21,24))
        self.assertEqual(digest(self.args['baseline']),proof['baseline_sha256'])
        self.assertNotEqual(proof['snapshot_sha256'],digest(self.args['baseline']['snapshot']))

    def test_same_bytes_unknown_inode_or_changing_identity(self):
        self.entries[1][3] += 1
        with self.assertRaisesRegex(Hold,'audit_owner'):
            audit_first_maintenance(**self.args)
        self.entries[1][3] -= 1
        changed = deepcopy(self.snapshot)
        changed['roots']['native-source'][1][3] += 1
        self.args['read_snapshot'] = Mock(side_effect=[self.snapshot,self.snapshot,changed])
        with self.assertRaisesRegex(Hold,'audit_changed'):
            audit_first_maintenance(**self.args)

    def test_unrelated_file_marker_and_custody_are_exact(self):
        for row, index in [(self.entries[2],3),(self.entries[1],4),(self.entries[1],7)]:
            row[index] += 1
            with self.assertRaisesRegex(Hold,'audit_(inventory|custody)'):
                audit_first_maintenance(**self.args)
            row[index] -= 1
        self.snapshot['markers'].clear()
        with self.assertRaisesRegex(Hold,'audit_inventory'):
            audit_first_maintenance(**self.args)

    def test_missing_receipt_or_envelope_is_never_reconstructed(self):
        for path in list(self.records):
            with self.subTest(path=path):
                original = self.records.pop(path)
                with self.assertRaisesRegex(Hold,'audit_(original|enrollment)'):
                    audit_first_maintenance(**self.args)
                self.assertNotIn(path,self.records)
                self.records[path] = original

    def test_missing_approval_owner_native_or_wrong_release(self):
        for port, reason in (('verify_approved_input','independent_approval'),
                ('verify_transition','audit_owner'),('read_native_selected','audit_native')):
            with self.assertRaisesRegex(Hold,reason):
                audit_first_maintenance(**dict(self.args, **{port:lambda *a:None}))
        self.args['intent'] = replace(self.args['intent'],successor_release_sha256='8'*64)
        with self.assertRaisesRegex(Hold,'audit_scope'):
            audit_first_maintenance(**self.args)

    def test_cannot_certify_reconciliation_or_a_different_original(self):
        original = self.observation
        for change in (dict(after_custody_sha256='7'*64), dict(verify_result_sha256='9'*64),
                dict(apply_result_sha256=digest(dict(status='already_applied',receipt=self.records[self.receipt])))):
            self.observation = replace(original,**change)
            with self.assertRaisesRegex(Hold,'audit_owner'):
                audit_first_maintenance(**self.args)
        for value in (True,original):
            with self.assertRaisesRegex(Hold,'audit_owner'):
                audit_first_maintenance(**dict(self.args,verify_transition=lambda _:value))
        with self.assertRaisesRegex(Hold,'audit_identity'):
            replace(original,apply_source=original.verify_source)

    def test_aliased_ports_are_refused(self):
        with self.assertRaisesRegex(Hold,'audit_ports'):
            audit_first_maintenance(**dict(self.args, read_native_selected=partial(self.args['read_original'])))
