"""Create-only prospective UIF successor-Control stop enrollment tests."""
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from uif.handoff_store import Hold, decode, digest, wire
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_held_cutover import HeldOverlayIntent, HeldReservation

import importlib.util

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('enroll_foo_project_stop',
                                              ROOT/'tools/delivery/enroll_foo_project_stop.py')
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)


class ProjectStopEnrollmentTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.stop = self.root/'stops'/'uif.json'; self.stop.parent.mkdir()
        self.enrollment_path = Path('/etc/uif/successor-control.json')
        self.projects = ('A', 'B', 'C', 'D', 'E', 'UIF')
        reservation = HeldReservation(*[letter * 64 for letter in 'abcd'])
        self.intent = HeldOverlayIntent('1'*64, '2'*64, '3'*64, 'a'*32, '4'*64,
            digest(dict(projects=self.projects, reservations=[asdict(reservation)])), '6'*64)
        selected = dict(unit='native.service', release_sha256='3'*64)
        row = dict(schema='uif.foo-isolated-readers/3', installation_sha256='1'*64,
            operation_sha256='4'*64, isolated_direction='forward', release_sha256='3'*64,
            selection_sha256=digest(selected), accounting_path='/account', accounting_sha256='7'*64,
            continuation_sha256='8'*64, deployment_sha256='9'*64, native_uid=1000,
            probe_unit='probe.service', destination={})
        self.binding = SimpleNamespace(row=row, pin=digest(row),
            endpoints=(Path('/run/held/native.sock'), Path('/run/held/probe.sock')))
        self.enrollment = dict(schema='uif.foo-isolated-successor-control/1', installation_sha256='1'*64,
            operation_sha256='4'*64, binding_sha256=digest(row), intent_sha256=digest(asdict(self.intent)),
            projects=list(self.projects), user_stop_path=str(self.stop), user_stop_generation=9,
            journal_directory='/journals', socket='/run/observation/resume.sock', peer_gid=123)
        self.pin = digest(self.enrollment)
        self.identity = ControlProcessIdentity(42, 'b'*32)
        self.records = {self.enrollment_path: self.enrollment}
        self.normal_owner_path = Path('/etc/uif/normal-owner.json')
        self.config = SimpleNamespace(installation_sha256='1'*64, control_unit='control.service')
        self.normal_owner_sha256 = 'd'*64
        self.proof = dict(effective_plan_path=Path('/effective'),effective_plan_sha256='e'*64,
                          retained_source_records=Path('/sources'))
        self.site = M.render(configuration_path=self.normal_owner_path,
                            configuration_sha256=self.normal_owner_sha256,
                            retained_source_records=self.proof['retained_source_records'])
        self.site_pin = M.sha256(self.site).hexdigest()
        self.manager = dict(LoadState='loaded',NeedDaemonReload='no',FragmentPath='/unit',DropInPaths='',
             ExecStart='{ path=/ctl ; argv[]=/ctl --site /site.py --site-sha256 '+self.site_pin+' ; ignore_errors=no }')
        self.plan = dict(installation_sha256=self.config.installation_sha256,directions=dict(
            predecessor=dict(release_sha256=self.intent.predecessor_release_sha256,units=dict(control=dict(
                unit=self.config.control_unit,execstart_sha256=M._unit_digest(self.manager))),
                members={'/site.py':dict(sha256=self.site_pin,custody={})}),
            forward=dict(release_sha256=self.intent.successor_release_sha256,
                roles=dict(control=dict(readers=[str(self.enrollment_path)])),
                members={str(self.enrollment_path):dict(sha256=self.pin)})))
        self.enterContext(patch.multiple(M,_plan=lambda raw:self.plan,
            _read=lambda path,pin,*args:self.site if path==Path('/site.py') else b'protected',
            _default_read_unit=lambda unit:self.manager))

        @contextmanager
        def directory(path, uid):
            self.assertEqual((path, uid), (self.stop.parent, 0))
            yield 7
        def read(_, name, uid):
            self.assertEqual(uid, 0)
            path = self.stop.parent/name
            return path.read_bytes() if path.exists() else None
        def publish(_, name, raw, uid):
            self.assertEqual(uid, 0)
            path = self.stop.parent/name
            if path.exists():
                self.assertEqual(path.read_bytes(), raw)
                return False
            path.write_bytes(raw)
            return True
        def normal_config(path, pin):
            self.assertEqual((path, pin), (self.normal_owner_path, self.normal_owner_sha256))
            return self.config
        def measured_identity(unit):
            self.assertEqual(unit, self.config.control_unit)
            return lambda:self.identity
        self.stack = self.enterContext(patch.multiple(M, protected_record=lambda path:self.records[Path(path)],
            _protected_directory=directory, _read_record_at=read, _publish_at=publish,
            read_foo_normal_owner_configuration=normal_config,
            bind_control_systemd_identity=measured_identity))
        self.root_patch = self.enterContext(patch.object(M.os, 'getresuid', return_value=(0, 0, 0)))

    def request(self, **changes):
        row = dict(schema='uif.foo-project-stop-operator-intent/1', project='UIF',
            installation_sha256='1'*64, operation_sha256='4'*64, successor_control_sha256=self.pin,
            user_stop_path=str(self.stop), user_stop_generation=9, user_stop=False,
            control_identity=dict(pid=self.identity.pid, invocation=self.identity.invocation))
        return row | changes

    def enroll(self, **changes):
        return M.enroll_foo_project_stop(enrollment_path=self.enrollment_path, enrollment_sha256=self.pin,
            binding=self.binding, intent=self.intent, projects=self.projects,
            operator_intent=self.request(**changes),
            authorize_local_control=lambda raw: self.identity)

    def bootstrap_request(self, **changes):
        row = dict(schema='uif.foo-project-stop-bootstrap-operator-intent/1', project='UIF',
            installation_sha256='1'*64, operation_sha256='4'*64, successor_control_sha256=self.pin,
            user_stop_path=str(self.stop), user_stop_generation=9, user_stop=False)
        return row | changes

    def bootstrap(self, *, paused=None, exclusion=True, **changes):
        request = self.bootstrap_request(**changes)
        pin = digest(dict(operator_intent=request, successor_control_path=str(self.enrollment_path),
                          successor_control_sha256=self.pin))
        return M.bootstrap_enroll_foo_project_stop(**self.proof, enrollment_path=self.enrollment_path,
            enrollment_sha256=self.pin, binding=self.binding, intent=self.intent, projects=self.projects,
            operator_intent=request, operator_intent_sha256=pin,
            normal_owner_path=self.normal_owner_path, normal_owner_sha256=self.normal_owner_sha256,
            verify_installer_exclusion=lambda:exclusion,
            read_paused_projects=lambda:self.projects if paused is None else paused)

    def test_creates_exact_prospective_record_then_reconciles_it(self):
        first = self.enroll()
        expected = dict(schema='uif.foo-control-user-stop/1', project='UIF', installation_sha256='1'*64,
            operation_sha256='4'*64, generation=9, user_stop=False)
        self.assertEqual((first.path, first.sha256, first.created),
                         (self.stop, digest(expected), True))
        self.assertEqual(decode(self.stop.read_bytes()), expected)
        self.assertFalse(self.enroll().created)

    def test_refuses_history_control_or_enrollment_substitution(self):
        for update in (
            dict(user_stop=True), dict(user_stop_generation=8), dict(project='ANQR'),
            dict(control_identity=dict(pid=43, invocation='b'*32)),
            dict(successor_control_sha256='f'*64), dict(user_stop_path='/other/stop'),
        ):
            with self.subTest(update=update), self.assertRaises(Hold):
                self.enroll(**update)
        with self.assertRaisesRegex(Hold, 'control'):
            M.enroll_foo_project_stop(enrollment_path=self.enrollment_path, enrollment_sha256=self.pin,
                binding=self.binding, intent=self.intent, projects=self.projects,
                operator_intent=self.request(), authorize_local_control=lambda raw: None)

    def test_conflicting_existing_original_and_changed_control_refuse(self):
        self.stop.write_bytes(wire(dict(schema='uif.foo-control-user-stop/1', project='UIF',
            installation_sha256='1'*64, operation_sha256='4'*64, generation=8, user_stop=False)))
        with self.assertRaisesRegex(Hold, 'original'):
            self.enroll()
        self.stop.unlink()
        calls = 0
        def changed(raw):
            nonlocal calls
            calls += 1
            return self.identity if calls == 1 else ControlProcessIdentity(43, 'c'*32)
        with self.assertRaisesRegex(Hold, 'changed'):
            M.enroll_foo_project_stop(enrollment_path=self.enrollment_path, enrollment_sha256=self.pin,
                binding=self.binding, intent=self.intent, projects=self.projects,
                operator_intent=self.request(), authorize_local_control=changed)
        self.assertFalse(self.stop.exists())

    def test_requires_root_for_the_protected_write(self):
        self.root_patch.stop()
        with patch.object(M.os, 'getresuid', return_value=(1000, 1000, 1000)), self.assertRaisesRegex(Hold, 'root'):
            self.enroll()

    def test_bootstrap_records_full_external_operator_lineage_before_stop(self):
        receipt = self.bootstrap()
        original = self.stop.parent/('.uif-project-stop-bootstrap-' + self.intent.operation_sha256 + '.json')
        self.assertEqual(receipt.operator_original_path, original)
        saved = decode(original.read_bytes())
        self.assertEqual(saved['operator_intent'], self.bootstrap_request())
        self.assertEqual(saved['control_identity'], dict(pid=42, invocation='b'*32))
        self.assertTrue(receipt.stop.created)
        self.assertTrue(receipt.operator_original_created)
        retry = self.bootstrap()
        self.assertFalse(retry.stop.created)
        self.assertFalse(retry.operator_original_created)

    def test_bootstrap_refuses_unpaused_or_missing_lineage(self):
        with self.assertRaisesRegex(Hold, 'prestate'):
            self.bootstrap(paused=self.projects[:-1])
        with self.assertRaisesRegex(Hold, 'prestate'):
            self.bootstrap(exclusion=False)
        self.stop.write_bytes(wire(dict(schema='uif.foo-control-user-stop/1', project='UIF',
            installation_sha256='1'*64, operation_sha256='4'*64, generation=9, user_stop=False)))
        with self.assertRaisesRegex(Hold, 'missing_original'):
            self.bootstrap()
        self.stop.unlink()
        with self.assertRaisesRegex(Hold, 'bootstrap_intent'):
            self.bootstrap(user_stop_generation=True)

    def test_bootstrap_rechecks_measured_control_and_rejects_operator_hash_mismatch(self):
        request = self.bootstrap_request()
        with self.assertRaisesRegex(Hold, 'bootstrap_intent'):
            M.bootstrap_enroll_foo_project_stop(**self.proof, enrollment_path=self.enrollment_path,
                enrollment_sha256=self.pin, binding=self.binding, intent=self.intent, projects=self.projects,
                operator_intent=request, operator_intent_sha256='e'*64,
                normal_owner_path=self.normal_owner_path, normal_owner_sha256=self.normal_owner_sha256,
                verify_installer_exclusion=lambda:True, read_paused_projects=lambda:self.projects)
        calls = 0
        def identity(unit):
            def read():
                nonlocal calls
                calls += 1
                return self.identity if calls == 1 else ControlProcessIdentity(43, 'c'*32)
            return read
        with patch.object(M, 'bind_control_systemd_identity', side_effect=identity), self.assertRaisesRegex(Hold, 'changed'):
            self.bootstrap()
        self.assertFalse(self.stop.exists())

    def test_same_installation_stale_owner_and_unit_are_rejected_before_creation(self):
        old = self.normal_owner_path
        self.normal_owner_path = Path('/other/config.json')
        with self.assertRaisesRegex(Hold, 'active_control'):
            self.bootstrap()
        self.normal_owner_path = old
        self.manager['ExecStart'] = self.manager['ExecStart'].replace('/site.py','/archive.py')
        with self.assertRaisesRegex(Hold, 'active_control'):
            self.bootstrap()
        self.assertFalse(list(self.stop.parent.iterdir()))
