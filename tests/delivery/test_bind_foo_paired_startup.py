"""Real owner construction with inert fixture reads, never starting a process."""
from copy import deepcopy
from dataclasses import asdict, replace
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

from uif.handoff_store import Hold, decode, digest, wire
from uif.stokowski_foo_held_cutover import HeldReservation
from uif.stokowski_foo_held_transport import HeldReadBinding
from uif.stokowski_foo_isolated_hold import (
    InertUnavailableHold, IsolatedUnavailableReservation, Unavailable, encode_inert_hold,
)
from uif.stokowski_foo_isolated_startup import IsolatedStartupOwners
from uif.stokowski_foo_isolation_artifacts import ROLES as IMAGE_ROLES
from tests.delivery.test_render_foo_successor_control import successor_control_inputs
from tools.delivery import bind_foo_paired_startup as M


class _PairedStartupFixture:
    scoped = False

    def setUp(self):
        fixture = successor_control_inputs()
        self.projects = fixture['projects']
        self.failed = IsolatedUnavailableReservation('00000000-0000-0000-0000-000000000001','UIF-1',
            Unavailable('attempt'),'publish','failed',None,Unavailable('error'),
            'a'*64,'1'*64,'b'*64,'c'*64,'d'*64,'e'*64,'f'*64)
        self.holds = {d:InertUnavailableHold(d,self.failed) for d in ('forward','rollback')}
        self.reservations = (HeldReservation('1'*64,'a'*64,'b'*64,'c'*64),
                             HeldReservation('2'*64,'3'*64,'4'*64,'5'*64))
        self.rows = [dict(project='UIF',issue_id='00000000-0000-0000-0000-000000000002',
            issue_identifier='UIF-2',state_name='publish',attempt=1,session_id='session-2',status='settling',
            settlement_sha256='6'*64,workspace_sha256='7'*64)]
        self.originals = [dict(issue_id=self.rows[0]['issue_id'],attempt_id='session-2',
            **asdict(self.reservations[1]))]
        if self.scoped:
            self.add_successor()
        self.intent = replace(fixture['intent'],custody_sha256=digest(dict(
            projects=self.projects,reservations=[asdict(row) for row in self.reservations])))
        self.custody = {key:getattr(self.failed,key) for key in M._CUSTODY}
        self.manifest_path = Path('/protected/stage/manifest.json')
        self.records, self.artifacts = {}, {}
        self.manifest = dict(schema='uif.foo-isolation-coupled-artifacts/1',installation_sha256='1'*64,
            operation_sha256='4'*64,held_intent_sha256=digest(asdict(self.intent)),custody_sha256=self.intent.custody_sha256,
            members={},directions=dict(predecessor={}))
        metadata = dict(uid=0,gid=0,mode=0o444,acl=None)
        for key,direction,release in (('forward','forward','3'*64),('inverse','rollback','6'*64)):
            folder = Path('/private')/key
            profile = dict(schema='uif.native-isolated-startup/1',project='UIF',direction=direction,
                paused_projects=list(self.projects),failed=[decode(encode_inert_hold(self.holds[direction]))['hold']],
                retrying=[dict(issue_id='00000000-0000-0000-0000-000000000003',issue_identifier='UIF-3',
                               attempt=110,error='paused',state_name=None,status=None,session_id=None)])
            checkpoint = dict(fixture['checkpoint'],socket='/run/bootstrap/held-'+direction+'.sock',
                failed_sha256=digest(profile['failed']),retrying_sha256=digest(profile['retrying']),
                settlements_sha256=digest(self.rows),settlements=deepcopy(self.rows),settlement_originals=deepcopy(self.originals))
            profile['checkpoint_sha256'] = digest(checkpoint)
            reader = dict(fixture['forward_reader'],isolated_direction=direction,
                release_sha256=release,continuation_sha256=digest(checkpoint))
            bindings = {role:{} for role in IMAGE_ROLES}
            for role,original in fixture['role_enrollments'].items():
                site = dict(original,direction=direction,handoff_path=str(folder/'handoff.json'),
                            observer_socket='/run/observers/'+direction+'-'+role+'.sock')
                startup = folder/'roles'/(role+'.json')
                self.put(startup,key,site,metadata,role,'startup')
                bindings[role] = dict(startup=str(startup),readers=[])
            bindings['native']['readers'] = [str(folder/'readers/native.json')]
            self.put(folder/'profile.json',key,profile,metadata,'native','startup')
            self.put(folder/'checkpoint.json',key,checkpoint,metadata,'native','startup')
            self.put(folder/'readers/native.json',key,reader,metadata,'native','reader')
            self.manifest['directions'][key] = dict(release_sha256=release,roles=bindings)
        self.original_reader = Mock(side_effect=lambda op,inv,direction:self.holds[direction])
        self.custody_reader = Mock(side_effect=lambda issue:deepcopy(self.custody))
        self.reservation_reader = Mock(side_effect=lambda:self.reservations)
        self.settlement_reader = Mock(side_effect=lambda op,inv:(deepcopy(self.rows),deepcopy(self.originals)))
        self.start_reader = Mock(return_value=True)
        self.excluded = True
        self.exclusion_reader = lambda:self.excluded
        self.enterContext(patch.object(M,'_read',side_effect=self.read))
        self.enterContext(patch('uif.stokowski_foo_held_transport.protected_record',side_effect=lambda path:deepcopy(self.records[Path(path)])))

    def put(self,target,key,row,metadata,role,kind):
        path = Path('/protected/stage')/key/target.name
        # role names can repeat with native reader name, so use full encoded locator.
        path = Path('/protected/stage')/key/(digest(str(target))+'.json')
        pin = digest(row)
        self.records[path] = deepcopy(row)
        self.artifacts[path] = (pin,deepcopy(metadata))
        member = self.manifest['members'].setdefault(str(target),dict(role=role,kind=kind,
            predecessor=None,forward=None,inverse=None))
        member[key] = dict(artifact=dict(path=str(path),sha256=pin),custody=deepcopy(metadata))

    def read(self,path,pin,custody=None):
        path = Path(path)
        if path == self.manifest_path:
            raw = wire(self.manifest)
        else:
            expected,metadata = self.artifacts[path]
            if expected != pin or custody != metadata:
                raise Hold('fixture pin or custody changed')
            raw = wire(self.records[path])
        if digest(decode(raw)) != pin:
            raise Hold('fixture bytes changed')
        return raw

    def bind(self, **overrides):
        args = dict(intent=self.intent,manifest_path=self.manifest_path,manifest_sha256=digest(self.manifest),
            projects=self.projects,read_surviving_original=self.original_reader,read_custody=self.custody_reader,
            read_reservations=self.reservation_reader,read_settlements=self.settlement_reader,
            verify_reviewed_start=self.start_reader,verify_installer_exclusion=self.exclusion_reader)
        return M.bind_paired_startup(**(args|overrides))


class PairedSuccessorTests(_PairedStartupFixture, TestCase):
    scoped = True

    def add_successor(self):
        from hashlib import sha256
        import os
        from tempfile import TemporaryDirectory
        from uif.effect_authority import Scope, SourcePin
        from uif.quota_handoff import LinearKey
        from uif.stokowski_cloudflare.remote_authority import NativeAssignment
        from uif.stokowski_foo_successor_reservations import SuccessorReservation
        from uif.stokowski_writable_native_admission import WritableNativeAuthorAdmission

        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.uid = os.getuid() or 1000
        work = self.root / 'UIF-42'
        work.mkdir(mode=0o700)
        (work / '.stokowski').mkdir(mode=0o700)
        info = work.stat()
        issue = '00000000-0000-4000-8000-000000000042'
        key = LinearKey('670a0a00-5534-469a-86d8-ed1077cd0000',
                        'ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0', issue)
        source = SourcePin('maldous/uif', 'develop', 'a'*40, 'b'*40, 'c'*40)
        assignment = NativeAssignment(Scope('1447590493', key), source, 'c'*64, 'd'*64, 4,
                                      ('d'*64,), expected_grant_sha256='e'*64)
        self.admission = WritableNativeAuthorAdmission(
            'UIF', work.name, assignment, work, (info.st_dev, info.st_ino), ('src/owned.py',), 'f'*64)
        marker = dict(attempt_id=assignment.attempts[0], scope_sha256=assignment.scope_sha256,
                      workspace_sha256=self.admission.placement_sha256)
        raw = wire(dict(issue_id=issue, identifier=work.name, state='investigate', kind='worker',
                        attempt=None, phase='report-unknown', original_status='failed', session_id=None,
                        scoped_author_delivery=True, scoped_author_original=marker,
                        scope_sha256=marker['scope_sha256'], report_posted=False, report=None,
                        result_text='', publication_event=None, event=None, target=None))
        self.file = work / '.stokowski/settlement.json'
        self.file.write_bytes(raw)
        self.file.chmod(0o600)
        self.rows.append(dict(project='UIF', issue_id=issue, issue_identifier=work.name,
            state_name='investigate', attempt=None, session_id=None, status='settling',
            settlement_sha256=sha256(raw).hexdigest(), scoped_author_original=marker, slot_held=True,
            workspace_sha256=digest(dict(path=str(work), device=info.st_dev, inode=info.st_ino))))
        reservation = HeldReservation('8'*64, '9'*64, 'a'*64, 'b'*64)
        self.extra = SuccessorReservation('UIF', issue, marker['attempt_id'], **asdict(reservation))
        self.reservations += (reservation,)
        self.originals.append(dict(issue_id=issue, attempt_id=marker['attempt_id'], **asdict(reservation)))

    def test_preserve_successor_in_both_directions_against_independent_owners(self):
        read = M.bind_successor_settlements(
            intent=self.intent, read_retained=lambda op, inv: (self.rows[:-1], self.originals[:-1]),
            read_scoped_rows=lambda op, inv: deepcopy(self.rows[-1:]),
            read_partition=lambda: (self.reservations[:-1], (self.extra,)),
            read_admission=lambda claim: self.admission, workspace_root=self.root,
            native_uid=self.uid, verify_installer_exclusion=self.exclusion_reader)
        with self.assertLogs('uif.native.observation', level='INFO') as logs:
            pair = self.bind(read_settlements=read)
            self.assertTrue(pair.preflight())
            original, admission = self.extra, self.admission
            for key in ('operation_id', 'issue_id', 'claim_sha256', 'fence_sha256',
                        'journals_sha256', 'replay_fence_sha256'):
                with self.subTest(key=key), self.assertRaises(Hold):
                    self.extra = replace(original, **{key:'e'*64})
                    pair.preflight()
            self.extra = original
            for key, value in (('placement_sha256','9'*64), ('workspace_directory',(1,2))):
                self.admission = replace(admission, **{key:value})
                with self.assertRaisesRegex(Hold, 'successor_workspace'):
                    pair.preflight()
            self.admission = admission
            self.file.write_bytes(b'changed')
            with self.assertRaisesRegex(Hold, 'capture_settlement_file'):
                pair.preflight()
        self.assertTrue(any('foo_paired_successor_attempt' in line for line in logs.output))
        self.assertTrue(any('foo_paired_successor_workspace' in line for line in logs.output))
        self.assertTrue(all(self.extra.issue_id not in line for line in logs.output))
        self.start_reader.assert_not_called()


class PairedStartupFactoryTests(_PairedStartupFixture, TestCase):
    def test_constructs_real_directional_owners_from_staged_files_without_start_proof(self):
        pair = self.bind()
        self.assertIs(type(pair.forward_owners),IsolatedStartupOwners)
        self.assertIs(type(pair.rollback_owners.binding),HeldReadBinding)
        self.assertTrue(pair.preflight())
        self.start_reader.assert_not_called()
        for owner,direction in ((pair.forward_owners,'forward'),(pair.rollback_owners,'rollback')):
            self.assertEqual(owner.binding.row['isolated_direction'],direction)
            self.assertTrue(str(owner.checkpoint_path).startswith('/protected/stage/'))
            self.assertIs(owner.read_surviving_original('4'*64,'a'*32,direction),self.holds[direction])

    def test_rejects_projected_original_when_independent_reader_is_missing_or_disagrees(self):
        with self.assertRaisesRegex(Hold,'ports'):
            self.bind(read_surviving_original=None)
        self.original_reader.side_effect = lambda *args:None
        with self.assertRaisesRegex(Hold,'original'):
            self.bind()

    def test_custody_and_independent_reservations_must_match_all_originals(self):
        self.custody['journal_sha256'] = '9'*64
        with self.assertRaisesRegex(Hold,'custody'):
            self.bind()
        self.custody['journal_sha256'] = 'b'*64
        self.reservations = self.reservations[:1]
        with self.assertRaisesRegex(Hold,'reservations'):
            self.bind()

    def test_actual_settlement_verifier_rejects_bad_independent_original_link(self):
        self.originals[0]['claim_sha256'] = '0'*64
        with self.assertRaisesRegex(Hold,'settlements_reservation'):
            self.bind()

    def test_preflight_rechecks_exclusion_and_staged_integrity(self):
        pair = self.bind()
        self.excluded = False
        with self.assertRaisesRegex(Hold,'exclusion'):
            pair.preflight()
        self.excluded = True
        owner = pair.forward_owners
        self.records[owner.checkpoint_path]['installer_unit'] = 'changed.service'
        with self.assertRaisesRegex(Hold,'bytes changed'):
            pair.preflight()

    def test_reviewed_start_reader_is_required_and_receives_exact_context_only(self):
        pair = self.bind()
        owner = pair.forward_owners
        identity_pair = (object(),object())
        self.assertTrue(owner.verify_reviewed_start(self.intent,digest(self.manifest),'forward',owner.binding.pin,
            owner.checkpoint_sha256,identity_pair,self.projects))
        self.start_reader.assert_called_once_with(self.intent,digest(self.manifest),'forward',owner.binding.pin,
            owner.checkpoint_sha256,identity_pair,self.projects)
        with self.assertRaisesRegex(Hold,'start_scope'):
            owner.verify_reviewed_start(self.intent,digest(self.manifest),'rollback',owner.binding.pin,
                owner.checkpoint_sha256,identity_pair,self.projects)
        self.start_reader.return_value = False
        with self.assertRaisesRegex(Hold,'start_unverified'):
            owner.verify_reviewed_start(self.intent,digest(self.manifest),'forward',owner.binding.pin,
                owner.checkpoint_sha256,identity_pair,self.projects)

    def test_reserved_original_changes_are_detected_between_reads(self):
        original = self.original_reader.side_effect
        count = 0
        def changing(*args):
            nonlocal count
            count += 1
            return original(*args) if count <= 2 else None
        self.original_reader.side_effect = changing
        with self.assertRaisesRegex(Hold,'original_changed'):
            self.bind()

    def test_aliased_ports_and_mismatched_checkpoint_direction_fail_closed(self):
        with self.assertRaisesRegex(Hold,'ports'):
            self.bind(read_custody=self.original_reader)
        target = '/private/inverse/checkpoint.json'
        image = self.manifest['members'][target]['inverse']
        path = Path(image['artifact']['path'])
        row = self.records[path]
        row['predecessor_invocation'] = 'b'*32
        pin = digest(row)
        image['artifact']['sha256'] = pin
        self.artifacts[path] = (pin,image['custody'])
        with self.assertRaisesRegex(Hold,'profile|checkpoint'):
            self.bind()


    def rewrite(self,target,key,changes):
        image = self.manifest['members'][target][key]
        path = Path(image['artifact']['path'])
        self.records[path].update(changes)
        pin = digest(self.records[path])
        image['artifact']['sha256'] = pin
        self.artifacts[path] = (pin,image['custody'])

    def test_role_identity_and_held_socket_aliases_fail_even_with_repinned_bytes(self):
        self.rewrite('/private/forward/roles/native.json','forward',dict(role_uid=2000))
        with self.assertRaisesRegex(Hold,'role_identity'):
            self.bind()
        self.rewrite('/private/forward/roles/native.json','forward',dict(role_uid=1000))
        self.rewrite('/private/forward/roles/control.json','forward',dict(observer_socket='/run/bootstrap/held-forward.sock'))
        with self.assertRaisesRegex(Hold,'role_socket'):
            self.bind()

    def test_constructor_and_preflight_never_write_or_probe_live_manager(self):
        with patch('os.open',side_effect=AssertionError('no file effects outside protected reader')), \
             patch('os.mkdir',side_effect=AssertionError('no directories')), \
             patch('os.replace',side_effect=AssertionError('no selection')), \
             patch('subprocess.check_output',side_effect=AssertionError('no manager probe')):
            self.assertTrue(self.bind().preflight())

    def test_reviewed_action_revalidates_material_without_repeating_the_outer_live_joins(self):
        pair = self.bind()
        owner = pair.forward_owners
        args = (self.intent,digest(self.manifest),'forward',owner.binding.pin,
                owner.checkpoint_sha256,(object(),object()),self.projects)
        self.assertEqual(self.reservation_reader.call_count,2)
        self.assertTrue(owner.verify_reviewed_start(*args))
        self.assertEqual(self.reservation_reader.call_count,2)
        self.assertTrue(pair.preflight())
        self.assertEqual(self.reservation_reader.call_count,4)
        self.reservation_reader.side_effect = [self.reservations,self.reservations[:1]]
        with self.assertRaisesRegex(Hold,'reservations'):
            pair.preflight()
        def change(*args):
            self.rows.clear()
            return True
        self.start_reader.side_effect = change
        with self.assertRaisesRegex(Hold,'settlements'):
            owner.verify_reviewed_start(*args)
