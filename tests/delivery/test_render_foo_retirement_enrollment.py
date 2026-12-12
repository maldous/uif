"""Verify the enrollment candidate cannot substitute for the protected owner inputs."""
from contextlib import contextmanager
from copy import deepcopy
import os
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from tools.delivery import render_foo_retirement_enrollment as enrollment
from uif.handoff_store import Hold, digest, wire
from uif import stokowski_foo_retirement_owner as owner


class RetirementEnrollmentTest(TestCase):
    def setUp(self):
        self.receiver = dict(configuration={'epoch': 4}, trust=None,
                             socket_roles={'native': {'uid': 881}, 'control': {'uid': 983}})
        installation = digest({'configuration': self.receiver['configuration'], 'trust': None})
        release = 'a' * 64
        self.config = SimpleNamespace(installation_sha256=installation, release_sha256=release,
            control_unit='control.service', workspace_root=Path('/var/uif/workspaces'),
            plan_heads=Path('/var/uif/plans'), plan_records=Path('/var/uif/plan-records'),
            stage_policies=Path('/var/uif/stages'), admission_leaves=Path('/var/uif/admission'),
            publisher_journal=Path('/var/uif/publisher'),
            native_workspace_endpoint=SimpleNamespace(uid=881), control_endpoint=SimpleNamespace(uid=983))
        self.profile = dict(schema='uif.foo-normal-source-owner-profile/1', installation_sha256=installation,
            release_sha256=release, source_unit='source.service', native_unit='native.service',
            source_root='/var/uif/source', approval_root='/var/uif/source-inbox',
            publication_journal='/var/uif/source-published', refresh_journal='/var/uif/refreshed')
        self.metadata = dict(schema='uif.foo-source-metadata/1', owner_sha256='b' * 64,
            source_profile_sha256=digest(self.profile), approval_root='/var/uif/plan-inbox',
            stage_approval_root='/var/uif/stage-inbox', outbox='/var/uif/plan-outbox', event_root='/var/uif/events')
        roles = {}
        for role in sorted(enrollment._ROLES):
            if role in enrollment._AUTHORITIES:
                root = '/opt/' + role
                entry = root + '/receiver.py'
                members = (entry, root + '/engine-bridge.mjs', root + '/authority.mjs')
            else:
                entry = '/opt/uif/' + role + '.py'
                members = (entry, *('/opt/uif/src/uif/' + name for name in
                                   (enrollment._FENCE_MODULE, *enrollment._ROLE_MODULES[role])))
            roles[role] = dict(unit=role + '.service', entry=entry, members=dict.fromkeys(members, 'c' * 64))
        authorities = {role: dict(database=f'/var/{role}/authority.sqlite', sockets=f'/run/{role}',
                                  material=dict(path=f'/var/{role}/receiver.json', sha256=digest(self.receiver)))
                       for role in enrollment._AUTHORITIES}
        self.native = {'source_records': '/var/uif/retained-source'}
        self.control = {'coordinator_epoch': 4}
        self.plan = dict(schema=enrollment.PLAN_SCHEMA, installation_sha256=installation, release_sha256=release,
            configuration_sha256='b' * 64, profile_sha256=digest(self.profile), metadata_sha256=digest(self.metadata),
            fence=dict(path='/etc/uif/fence.json', gid=812), enrollment_path='/etc/uif/enrollment.json',
            clearances='/etc/uif/independent-clearances',
            native_material=dict(path=str(owner.NATIVE_CONFIG), sha256=digest(self.native)),
            control_material=dict(path=str(owner.CONTROL_CONFIG), sha256=digest(self.control)),
            roles=roles, authorities=authorities)

    def render(self, plan=None):
        return enrollment.render(config=self.config, profile=self.profile, metadata=self.metadata,
            plan=self.plan if plan is None else plan, configuration_sha256='b' * 64,
            profile_sha256=digest(self.profile), metadata_sha256=digest(self.metadata))

    def test_render_binds_exact_enrollment_and_wiring(self):
        rendered = self.render()
        record = rendered['enrollment']['record']
        self.assertEqual(record['fence_sha256'], digest(rendered['fence']['record']))
        self.assertEqual(rendered['environment'][enrollment.PIN_ENV], record['fence_sha256'])
        self.assertEqual(rendered['fence']['mode'], '0440')
        self.assertEqual(rendered['source_argv'], ['--retirement-enrollment', '/etc/uif/enrollment.json',
            '--retirement-enrollment-sha256', digest(record)])
        self.assertEqual(record['closures']['standby'], self.plan['roles']['standby']['members'])
        self.assertEqual(self.render(), rendered)

    def test_rejects_clearance_overlap_incomplete_closure_and_role_substitution(self):
        cases = (
            ({'clearances': self.metadata['approval_root'] + '/clearances'}, 'overlap'),
            ({'roles': self.plan['roles'] | {'native': self.plan['roles']['native'] | {'members': {}}}}, 'role'),
            ({'roles': self.plan['roles'] | {'standby': self.plan['roles']['candidate'] |
                {'unit': 'standby.service'}}}, 'role_binding'),
            ({'profile_sha256': 'e' * 64}, 'binding'),
            ({'native_material': self.plan['control_material']}, 'reference'),
        )
        for changes, reason in cases:
            with self.subTest(changes=changes), self.assertRaisesRegex(Hold, reason):
                self.render(self.plan | changes)

    def test_render_accepts_full_role_closures_and_bounds_aggregate_plan(self):
        for role, size in (('native', 362), ('publisher', 283), ('source', 512)):
            members = self.plan['roles'][role]['members']
            members.update({f'/opt/uif/dependencies/{role}/module_{index:03}.py': 'd' * 64
                            for index in range(size - len(members))})
        rendered = self.render()
        self.assertGreater(len(wire(rendered['enrollment']['record'])), 128_000)
        self.assertEqual(len(rendered['enrollment']['record']['closures']['source']), 512)
        source = self.plan['roles']['source']['members']
        oversized = deepcopy(self.plan)
        for role in ('native', 'publisher', 'source'):
            members = oversized['roles'][role]['members']
            deep = ('/' + 'a' * 120) * 8
            members.update({deep + path: members.pop(path) for path in list(members) if '/dependencies/' in path})
        with self.assertRaisesRegex(Hold, 'plan_size'):
            self.render(oversized)
        source['/opt/uif/dependencies/extra.py'] = 'd' * 64
        with self.assertRaisesRegex(Hold, 'plan_role'):
            self.render()

    def test_check_requires_actual_fence_and_genuine_consumer_enrollment(self):
        rendered = self.render()
        stored = {owner.NATIVE_CONFIG: self.native, owner.CONTROL_CONFIG: self.control,
                  Path(rendered['enrollment']['path']): rendered['enrollment']['record']}
        for row in self.plan['authorities'].values():
            stored[Path(row['material']['path'])] = self.receiver

        @contextmanager
        def fence(*, exclusive):
            self.assertFalse(exclusive)
            yield lambda: rendered['fence']['record']

        self.enterContext(patch.object(enrollment, 'retirement_lock', side_effect=fence))
        self.enterContext(patch.object(Path, 'lstat', return_value=SimpleNamespace(st_gid=812)))
        self.enterContext(patch.object(owner, 'protected_record', side_effect=lambda path: deepcopy(stored[path])))
        self.enterContext(patch.object(owner, '_protected_enrollment_record', side_effect=lambda path: deepcopy(stored[path])))
        self.enterContext(patch.object(owner, 'validate_retirement_material',
                                     return_value=(None, None, Path(self.native['source_records']))))
        self.enterContext(patch.object(enrollment, '_read_member', return_value=b'reviewed'))
        native_launch = self.enterContext(patch.object(enrollment, '_native_launch'))
        args = dict(config=self.config, profile=self.profile, plan=self.plan, rendered=rendered)
        with patch.dict(os.environ, rendered['environment'] | {enrollment.PIN_ENV: ''}):
            with self.assertRaisesRegex(Hold, 'check_environment'):
                enrollment.check(**args)
        with patch.dict(os.environ, rendered['environment']):
            self.assertEqual(enrollment.check(**args)['status'], 'retirement-enrollment-inputs-verified')
            native_launch.assert_called_once_with(b'reviewed', digest(self.native), Path('/run/candidate/native.sock'))
            standby = self.plan['authorities']['standby']['material']
            foreign = self.receiver | {'configuration': {'epoch': 5}}
            stored[Path(standby['path'])] = foreign
            with patch.dict(standby, {'sha256': digest(foreign)}):
                with self.assertRaisesRegex(Hold, 'authority_installation'):
                    enrollment.check(**args)
            stored[Path(rendered['enrollment']['path'])] = rendered['enrollment']['record'] | {'units': {}}
            with self.assertRaisesRegex(Hold, 'foo_retirement_material'):
                enrollment.check(**args)
