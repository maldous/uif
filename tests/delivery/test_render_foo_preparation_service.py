"""Offline systemd composition through the real preparation ports."""
from dataclasses import replace
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from tools.delivery import produce_foo_install_preparation as producer
from tools.delivery import render_foo_preparation_service as service
from uif.handoff_store import Hold, decode, digest
import test_produce_foo_install_preparation as production_fixture

MODULE = 'tools.delivery.render_foo_preparation_service.'


class PreparationServiceTests(TestCase):
    def setUp(self):
        f = self.production = production_fixture.ProductionPreparationTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.plan_path = Path('/synthetic/preparation-service.json')
        self.proposal_root = f.prepared_root.parent / 'proposals'
        self.proposal_root.mkdir(mode=0o700)
        self.invocation_root = Path('/synthetic/preparation-invocations')
        self.operation = f.operation
        self.owner_unit = service.UNIT_PREFIX + self.operation + '.service'
        f.processes[self.owner_unit] = f.processes.pop('release.service')
        template = f.row['profile']
        template['owner_unit'] = self.owner_unit
        self.plan = dict(schema=service.SCHEMA, native_unit=template['native_unit'],
            installer_unit=template['installer_unit'], interpreter='/usr/bin/python3',
            entry='/opt/uif-normal/tools/delivery/render_foo_preparation_service.py',
            invocation_root=str(self.invocation_root), proposal_root=str(self.proposal_root))
        self.invocation_path = self.invocation_root / ('invocation-' + self.operation + '.json')
        self.invocation = dict(schema=service.INVOCATION, operation=self.operation,
            production_profile={'path': str(f.production_profile), 'sha256': digest(f.row)},
            reviewed_profile=None)
        f.records.update({self.plan_path: self.plan, self.invocation_path: self.invocation})
        self.proposal_path = self.proposal_root / ('proposal-' + self.operation + '.json')
        self.read = self.enterContext(patch(MODULE+'protected_record',
                                           side_effect=producer.protected_record))
        self.enterContext(patch(MODULE+'bind_control_systemd_identity',
            side_effect=lambda unit: lambda: f.processes[unit]))

    def invoke(self):
        return service.run(plan_path=self.plan_path, plan_sha256=digest(self.plan),
                           operation=self.operation)

    def test_render_active_main_process_without_auto_start(self):
        outputs = service.render(self.plan, plan_path=self.plan_path, plan_sha256=digest(self.plan))
        self.assertEqual(set(outputs), {service.UNIT})
        unit = outputs[service.UNIT].decode()
        self.assertIn('Type=exec\nUser=0\nGroup=0\nUMask=0077\n', unit)
        self.assertIn('Restart=no\n', unit)
        self.assertIn('ExecStart=/usr/bin/python3 -I -B /opt/uif-normal/tools/delivery/'
                      'render_foo_preparation_service.py run --plan '
                      + str(self.plan_path) + ' --plan-sha256 ' + digest(self.plan)
                      + ' --operation %i\n', unit)
        self.assertNotIn('[Install]', unit)
        self.assertNotIn('Requires=', unit)
        self.assertNotIn('Wants=', unit)

    def test_service_round_trip_uses_separate_approved_inputs(self):
        f = self.production
        result = self.invoke()
        self.assertEqual(set(result), {'status', 'leaf', 'proposal_sha256', 'profile_sha256',
                                       'installation_performed'})
        self.assertEqual(result['status'], 'proposal')
        self.assertFalse(f.target.exists())
        self.assertEqual(self.proposal_path.stat().st_mode & 0o777, 0o600)
        original_inode = self.proposal_path.stat().st_ino
        self.assertEqual(self.invoke(), result)
        self.assertEqual(self.proposal_path.stat().st_ino, original_inode)
        records = decode(self.proposal_path.read_bytes(), limit=service.PROPOSAL_LIMIT)['files']
        profile = decode(records['profile-proposal.json'].encode())
        self.invocation['reviewed_profile'] = {'path': str(f.consumer_profile), 'sha256': digest(profile)}
        with self.assertRaises(FileNotFoundError):
            self.invoke()
        self.assertFalse(f.target.exists())

        f.records[f.consumer_profile] = profile
        f.fixture.files[f.fixture.pins.review_path] = records['review-proposal.json'].encode()
        f.records[f.fixture.pins.successor_source_path] = decode(
            records['successor-source-proposal.json'].encode())
        # A new systemd invocation keeps the same enrolled unit and observes the
        # same predecessor. The previous proposal owner's lifetime is irrelevant.
        new_pid = max(process.pid for process in f.processes.values()) + 1
        f.processes[self.owner_unit] = replace(f.processes[self.owner_unit], pid=new_pid, invocation='7'*32)
        with patch.object(service.os, 'getpid', return_value=new_pid):
            prepared = self.invoke()
        self.assertEqual(prepared['status'], 'prepared')
        self.assertFalse(prepared['installation_performed'])
        self.assertTrue(f.target.exists())
        self.assertEqual(self.proposal_path.stat().st_ino, original_inode)
        f.fixture.helper.live.assert_not_called()

    def test_review_requires_retained_exact_proposal(self):
        f = self.production
        self.invoke()
        retained = decode(self.proposal_path.read_bytes(), limit=service.PROPOSAL_LIMIT)
        self.assertEqual(retained['operation'], self.operation)
        self.assertEqual(retained['production_profile_sha256'],
                         self.invocation['production_profile']['sha256'])
        self.invocation['reviewed_profile'] = {
            'path': str(f.consumer_profile), 'sha256': retained['profile_sha256']}
        self.proposal_path.unlink()
        with patch(MODULE+'prepare_foo_install_original') as prepare:
            with self.assertRaises(FileNotFoundError):
                self.invoke()
        prepare.assert_not_called()
        self.assertFalse(f.target.exists())
        self.assertFalse(self.proposal_path.exists())

    def test_rehashed_production_profile_cannot_reuse_prior_review(self):
        f = self.production
        original = self.invoke()
        # Moving the same build original leaves its rendered consumer profile
        # identical. The proposal still binds the earlier production profile.
        other_build = Path('/synthetic/other-build.json')
        f.records[other_build] = f.build
        f.row['build_path'] = str(other_build)
        self.invocation['production_profile']['sha256'] = digest(f.row)
        self.invocation['reviewed_profile'] = {
            'path': str(f.consumer_profile), 'sha256': original['profile_sha256']}
        with patch(MODULE+'prepare_foo_install_original') as prepare:
            with self.assertRaisesRegex(Hold, 'foo_preparation_service_proposal_conflict'):
                self.invoke()
        prepare.assert_not_called()
        self.assertFalse(f.target.exists())

    def test_new_consumer_pin_cannot_replace_retained_review_target(self):
        f = self.production
        original = self.invoke()
        native_unit = f.row['profile']['native_unit']
        native = replace(f.processes[native_unit], pid=91, invocation='9'*32)
        f.processes[native_unit] = native
        f.fixture.live.return_value = (native, *f.fixture.live.return_value[1:])
        changed = decode(f.produce()['profile-proposal.json'], limit=service.LIMIT)
        self.assertNotEqual(digest(changed), original['profile_sha256'])
        f.records[f.consumer_profile] = changed
        self.invocation['reviewed_profile'] = {
            'path': str(f.consumer_profile), 'sha256': digest(changed)}
        with patch(MODULE+'prepare_foo_install_original') as prepare:
            with self.assertRaisesRegex(Hold, 'foo_preparation_service_proposal_conflict'):
                self.invoke()
        prepare.assert_not_called()
        self.assertFalse(f.target.exists())

    def test_wrong_pid_refuses_before_opening_operation_profile(self):
        f = self.production
        owner = f.processes[self.owner_unit]
        f.processes[self.owner_unit] = replace(owner, pid=owner.pid + 1)
        with self.assertRaisesRegex(Hold, 'foo_preparation_service_owner'):
            self.invoke()
        self.read.assert_called_once_with(self.plan_path)

    def test_refuses_replacement_of_private_proposal(self):
        self.proposal_path.write_bytes(b'uncertain original')
        self.proposal_path.chmod(0o600)
        with self.assertRaisesRegex(Hold, 'foo_preparation_service_proposal_conflict'):
            self.invoke()
        self.assertEqual(self.proposal_path.read_bytes(), b'uncertain original')

    def test_wrong_operation_or_consumer_pin_rejected(self):
        self.invocation['operation'] = 'f'*32
        with self.assertRaisesRegex(Hold, 'foo_preparation_service_invocation'):
            self.invoke()
        self.invocation['operation'] = self.operation
        self.invoke()
        self.invocation['reviewed_profile'] = {
            'path': str(self.production.consumer_profile), 'sha256': 'a'*64}
        with self.assertRaisesRegex(Hold, 'foo_preparation_service_review_changed'):
            self.invoke()
        self.assertFalse(self.production.target.exists())

    def test_render_refuses_unsafe_service_command_fields(self):
        for key, value in [('entry', '/opt/uif/%i.py'),
                           ('installer_unit', 'installer.service\nExecStart=/bin/false'),
                           ('proposal_root', self.plan['invocation_root'])]:
            changed = {**self.plan, key: value}
            with self.subTest(key=key), self.assertRaises(Hold):
                service.render(changed, plan_path=self.plan_path, plan_sha256=digest(changed))
