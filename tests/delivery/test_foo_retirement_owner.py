"""Exercise SOURCE with real lock contention and the real archive and adoption paths."""
from copy import deepcopy
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import patch

import test_stokowski_foo_metadata_retirement as metadata
from test_foo_retirement_fence import _fixture_metadata
from uif import stokowski_foo_retirement_owner as owner
from uif import stokowski_foo_retirement_fence as fence
from uif.handoff_store import Hold, digest, wire


class ProtectedEnrollmentBudgetTests(TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.directory / 'enrollment.json'
        self.enterContext(patch.object(owner, '_protected_ancestors'))
        self.enterContext(patch.object(owner, '_root_protected',
            side_effect=lambda info: info.st_uid == os.getuid() and not info.st_mode & 0o022))

    def write(self, row):
        self.path.write_bytes(wire(row))
        self.path.chmod(0o644)
        return dict(path=str(self.path), sha256=digest(row))

    def test_only_opted_in_retirement_schemas_use_the_larger_protected_reader(self):
        for schema in (owner.ENROLLMENT_SCHEMA, owner.ENROLLMENT_PLAN_SCHEMA):
            record = dict(schema=schema, closures={str(i): 'a' * 512 for i in range(400)})
            reference = self.write(record)
            self.assertEqual(owner._pinned(reference, schema=schema), record)
            with patch.object(owner, 'protected_record', side_effect=Hold('input_size')) as standard:
                with self.assertRaisesRegex(Hold, 'input_size'):
                    owner._pinned(reference)
                standard.assert_called_once_with(self.path)
        with patch.object(owner, '_protected_enrollment_record') as enlarged:
            with self.assertRaisesRegex(Hold, 'record_schema'):
                owner._pinned(reference, schema='arbitrary-record/1')
            enlarged.assert_not_called()
        with self.assertRaisesRegex(Hold, 'record_schema'):
            owner._pinned(reference, schema=owner.ENROLLMENT_SCHEMA)

    def test_exact_mebibyte_budget_and_custody_still_apply(self):
        record = dict(schema=owner.ENROLLMENT_SCHEMA, closures='')
        record['closures'] = 'a' * (owner.MAX_ENROLLMENT_BYTES - len(wire(record)))
        reference = self.write(record)
        self.assertEqual(self.path.stat().st_size, owner.MAX_ENROLLMENT_BYTES)
        self.assertEqual(owner._pinned(reference, schema=owner.ENROLLMENT_SCHEMA), record)
        self.path.chmod(0o666)
        with self.assertRaisesRegex(Hold, 'enrollment_custody'):
            owner._pinned(reference, schema=owner.ENROLLMENT_SCHEMA)
        self.path.chmod(0o644)
        os.link(self.path, self.directory / 'hardlink')
        with self.assertRaisesRegex(Hold, 'enrollment_custody'):
            owner._pinned(reference, schema=owner.ENROLLMENT_SCHEMA)
        (self.directory / 'hardlink').unlink()
        reference = self.write(record | {'closures': record['closures'] + 'a'})
        with patch.object(owner, 'decode') as decode:
            with self.assertRaisesRegex(Hold, 'enrollment_size'):
                owner._pinned(reference, schema=owner.ENROLLMENT_SCHEMA)
            decode.assert_not_called()


class RetirementOwnerTests(IsolatedAsyncioTestCase):
    def setUp(self):
        f = self.f = metadata.SourceMetadataRetirement()
        # Register all fixture exits on the running async test case.
        f.addCleanup = self.addCleanup
        f.setUp()
        self.site = f.site
        config = f.config
        self.record = dict(schema=fence.SCHEMA, installation_sha256=config.installation_sha256,
                           release_sha256=config.release_sha256)
        lock = f.root / 'fence'
        lock.write_bytes(wire(self.record))
        self.enterContext(patch.dict(os.environ, {fence.FILE_ENV: str(lock),
             fence.PIN_ENV: sha256(lock.read_bytes()).hexdigest()}))
        self.enterContext(patch.object(fence, '_metadata', _fixture_metadata))
        self.values = {}
        def provision(path, value):
            self.values[path] = value
            return dict(path=str(path), sha256=digest(value))
        units = {r: r + '.service' for r in owner._ROLES}
        self.profile = dict(native_unit=units['native'], source_unit=units['source'])
        self.enrollment = dict(schema='uif.foo-retirement-enrollment/1',
            installation_sha256=config.installation_sha256, release_sha256=config.release_sha256,
            fence_sha256=os.environ[fence.PIN_ENV], units=units,
            clearances=str(f.root / 'clearances'),
            native_material=provision(owner.NATIVE_CONFIG, {'source_records': str(f.retained_records)}),
            control_material=provision(owner.CONTROL_CONFIG, {'coordinator_epoch': 4}),
            closures={role: {} for role in units},
            socket_roots={role: str(f.root / role) for role in ('candidate', 'standby')},
            databases={role: str(f.root / (role + '.sqlite')) for role in ('candidate', 'standby')})
        self.reference = provision(f.root / 'enrollment', self.enrollment)
        roles = {r: dict(pid=i, unit=unit, invocation=f'{i:032x}', argv_sha256='c'*64)
                 for i, (r, unit) in enumerate(units.items(), 1)}
        self.approval = dict(schema='uif.foo-retirement-clearance/1', subject_sha256=f.subject,
            rotation_sha256=digest(f.approval), enrollment_sha256=self.reference['sha256'],
            participants=roles, inventory_sha256='d'*64, issue_identifier='UIF-42',
            holds_sha256=digest(dict(projects=['UIF'], settling=[], retries=[])))
        self.clearance = f.root / 'clearances' / ('clearance-' + f.subject + '.json')
        provision(self.clearance, self.approval)

        def read(path):
            if path not in self.values:
                raise FileNotFoundError(path)
            return deepcopy(self.values[path])

        self.enterContext(patch.object(owner, 'protected_record', side_effect=read))
        self.enterContext(patch.object(owner, '_protected_enrollment_record', side_effect=read))
        self.enterContext(patch.object(owner, 'validate_retirement_material',
                                       return_value=(None, None, f.retained_records)))
        self.participant = self.enterContext(patch.object(owner, '_participant'))
        self.state = dict(projects=[dict(name='UIF', paused=True,
            counts=dict(tracked_tasks=0, queued=0, gates=0))], counts=dict(gates=0), gates=[],
            pool=dict(global_running=0, projects=[dict(name='UIF', running=0, paused=True)]),
            running=[], retrying=[], queued=[])
        from uif.stokowski_foo_retirement_readback import _paused_holds
        self.enterContext(patch.object(owner, 'read_idle', side_effect=lambda **q:
            digest(_paused_holds(self.state, q['issue'], q['identifier']))))
        self.stores = self.enterContext(patch(
            'uif.stokowski_foo_retirement_stores.verify_retirement_stores', return_value=True))
        self.custody = self.enterContext(patch(
            'uif.stokowski_foo_retirement_custody.verify_retirement_custody', return_value=True))
        self.service = self.bind()

    def bind(self):
        return owner.RetirementOwner(self.f.config, self.profile,
                                     self.reference['path'], self.reference['sha256'])

    def intact(self):
        self.assertEqual(tuple(p.read_bytes() for p in self.f.heads), self.f.old_heads)
        self.assertFalse(any(p.exists() for p in self.f.archives))

    async def test_exclusion_rechecks_and_adopts_once(self):
        def verify(**kwargs):
            if self.custody.call_count > 1:
                with self.assertRaisesRegex(Hold, 'busy'), fence.shared_retirement_fence():
                    pass
            return True
        self.custody.side_effect = verify
        await self.service.reconcile(self.site)
        self.assertEqual(tuple(p.read_bytes() for p in self.f.archives), self.f.old_heads)
        self.assertEqual(tuple(p.read_bytes() for p in self.f.heads), self.f.new_heads)
        count = self.custody.call_count
        self.assertGreaterEqual(count, 7)
        await self.bind().reconcile(self.site)
        self.assertEqual(self.custody.call_count, count)
        with fence.shared_retirement_fence():
            pass

    async def test_busy_never_archives(self):
        with fence.shared_retirement_fence():
            await self.service.reconcile(self.site)
        self.intact()

    async def test_interruption_and_same_original_resume(self):
        unlink = os.unlink
        def interrupt(name, *args, **kwargs):
            unlink(name, *args, **kwargs)
            if name == self.f.heads[0].name:
                raise OSError('lost acknowledgment')
        with patch.object(os, 'unlink', interrupt):
            await self.service.reconcile(self.site)
        self.assertFalse(self.f.heads[0].exists())
        self.assertEqual(self.f.heads[1].read_bytes(), self.f.old_heads[1])
        await self.bind().reconcile(self.site)
        self.assertEqual(tuple(p.read_bytes() for p in self.f.archives), self.f.old_heads)
        self.assertEqual(tuple(p.read_bytes() for p in self.f.heads), self.f.new_heads)

    async def test_missing_clearance_or_different_rotation(self):
        del self.values[self.clearance]
        await self.service.reconcile(self.site)
        self.intact()
        self.values[self.clearance] = self.approval | {'rotation_sha256': 'b'*64}
        await self.service.reconcile(self.site)
        self.intact()
        self.participant.assert_not_called()

    async def test_duplicate_or_missing_participant(self):
        participants = self.approval['participants']
        participants['control']['pid'] = participants['source']['pid']
        await self.service.reconcile(self.site)
        self.intact()
        del participants['native']
        await self.service.reconcile(self.site)
        self.intact()
        self.participant.assert_not_called()

    async def test_nonidle_or_changed_holds(self):
        for target, key, value in ((self.state, 'gates', [{}]), (self.state['counts'], 'gates', 1),
                (self.state['pool'], 'global_running', 1), (self.state['projects'][0], 'paused', False),
                (self.state['pool']['projects'][0], 'paused', False),
                (self.state['projects'][0]['counts'], 'tracked_tasks', 1),
                (self.approval, 'holds_sha256', 'b'*64)):
            with self.subTest(key=key), patch.dict(target, {key: value}):
                await self.service.reconcile(self.site)
                self.intact()

    async def test_drift_after_preflight_before_archive(self):
        for port in (self.stores, self.custody):
            port.side_effect = [True, False]
            await self.service.reconcile(self.site)
            self.intact()
            port.side_effect = None
        self.participant.side_effect = [None]*6 + [Hold('changed')]
        await self.service.reconcile(self.site)
        self.intact()

    async def test_material_changed_under_exclusion(self):
        self.custody.side_effect = lambda **kwargs: not self.values[owner.CONTROL_CONFIG].update(coordinator_epoch=5)
        await self.service.reconcile(self.site)
        self.intact()
        with self.assertRaisesRegex(Hold, 'material'):
            self.bind()
