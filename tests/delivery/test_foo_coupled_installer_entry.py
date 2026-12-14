"""Check the protected launcher boundary without any service operation."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from tools.delivery.run_foo_install_owner import bind_coupled_owner
from uif.handoff_store import Hold
from uif.stokowski_foo_held_installer import SuccessorControl


class CoupledEntryTests(TestCase):
    def setUp(self):
        self.args = dict(manifest_path='/stage/manifest', manifest_sha256='a'*64,
            review_path='/stage/review', review_sha256='b'*64,
            installer_enrollment_path='/owner/enrollment', installer_enrollment_sha256='c'*64,
            effective_plan_path='/owner/plan', effective_plan_sha256='d'*64, authority={},
            successor_control=SuccessorControl('1'*64, *(lambda: None for _ in range(5))),
            intent=SimpleNamespace(installation_sha256='e'*64), verify_installer_exclusion=lambda: True)
        self.ports = {}
        for module, names in {
            'isolation_review': ('bind_foo_isolation_review',),
            'isolation_effective': ('bind_foo_isolation_effective_observer',),
            'isolation_artifacts': ('bind_foo_isolation_artifacts',),
            'coupled_isolation': ('bind_coupled_isolation', 'bind_coupled_isolation_resume',
                                  'bind_installer_reservations'),
        }.items():
            for name in names:
                self.ports[name] = self.enterContext(patch('uif.stokowski_foo_' + module + '.' + name))

    def test_production_enrollment_requires_control_before_binding_effects(self):
        with self.assertRaisesRegex(Hold, 'isolation_control'):
            bind_coupled_owner(**dict(self.args, successor_control=None))
        for port in self.ports.values():
            port.assert_not_called()

    def test_enrolled_production_ports(self):
        owner = bind_coupled_owner(**self.args)
        ports = self.ports
        self.assertIs(owner, ports['bind_coupled_isolation'].return_value)
        observed = ports['bind_foo_isolation_artifacts'].call_args.kwargs
        self.assertIs(observed['verify_enrolled_review'], ports['bind_foo_isolation_review'].return_value)
        self.assertIs(observed['observe_effective'], ports['bind_foo_isolation_effective_observer'].return_value)
        self.assertIs(ports['bind_coupled_isolation'].call_args.kwargs['read_reservations'],
                      ports['bind_installer_reservations'].return_value)
        ports['bind_coupled_isolation_resume'].assert_not_called()

    def test_resume_reconstruction_never_reopens_the_stop_path(self):
        owner = bind_coupled_owner(**self.args, resume_recovery_original_sha256='f'*64)
        self.assertIs(owner, self.ports['bind_coupled_isolation_resume'].return_value)
        self.ports['bind_coupled_isolation'].assert_not_called()

    def test_role_plan_and_authorization_are_distinct_and_not_overridable(self):
        for change in (dict(review_path='/owner/enrollment'), dict(effective_plan_path='/stage/manifest'),
                       dict(verify_enrolled_review=lambda request: True), dict(observe_effective=lambda: {})):
            with self.assertRaisesRegex(Hold, 'enrollment'):
                bind_coupled_owner(**dict(self.args, **change))
        for port in self.ports.values():
            port.assert_not_called()

    def test_surviving_owner_supplies_every_switch_and_observation_port(self):
        expected = {name:object() for name in ('stop','observe_stop','observe_start','switch','restore')}
        args = dict(self.args, bootstrap={'lifetime':object()}, operation_directory='/original',
                    forward_owners=object(), rollback_owners=object(), projects=('UIF',),
                    verify_persistent_exclusion=lambda:True)
        with patch('uif.stokowski_foo_isolation_switch.bind_foo_isolation_switch',return_value=expected) as bind:
            for key in expected:
                with self.assertRaisesRegex(Hold,'override'):
                    bind_coupled_owner(**args, **{key:object()})
            bind.assert_not_called()
            bind_coupled_owner(**args)
        actual = self.ports['bind_coupled_isolation'].call_args.kwargs
        for key,value in expected.items():
            self.assertIs(actual[key],value)
        for key in ('read_reservations','artifacts','intent','forward_owners','rollback_owners'):
            self.assertIs(bind.call_args.kwargs[key],actual[key])

    def test_enrolled_control_uses_the_same_authority_and_originals_as_installer(self):
        from uif import stokowski_foo_held_authority_readback as authority
        from uif import stokowski_foo_isolation_control as control
        options = self.args.copy()
        expected = options.pop('successor_control')
        options.update(successor_enrollment=dict(enrollment_path='/protected/control'),
            authority=dict(authority_path='/protected/authority',authority_sha256='3'*64,
                           observe_authority=object()),
            forward_owners=SimpleNamespace(binding=object()),operation_directory='/private/operation',
            projects=('UIF',))
        with patch.object(authority,'bind_foo_held_authority_readback') as read, \
                patch.object(control,'bind_foo_successor_control',return_value=expected) as bind:
            with self.assertRaisesRegex(Hold,'isolation_control'):
                bind_coupled_owner(**options,successor_control=expected)
            read.assert_not_called()
            bind_coupled_owner(**options)
        self.assertEqual(read.call_args.kwargs['enrollment_path'],'/protected/authority')
        self.assertIs(bind.call_args.kwargs['read_authority'],read.return_value)
        self.assertIs(bind.call_args.kwargs['read_original_reservations'],
                      self.ports['bind_installer_reservations'].return_value)
        self.assertIs(self.ports['bind_coupled_isolation'].call_args.kwargs['successor_control'],expected)
