from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch

from uif.handoff_store import Hold, wire
from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from uif import stokowski_foo_normal_control_readers as readers


class ControlReaderTest(TestCase):
    def setUp(self):
        self.hint = OrdinaryAdmissionCandidate('UIF', 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', 'b'*64)

    def test_fresh_issue_observation_uses_approved_source_and_enrolled_native(self):
        source = object()
        plan = NS(checkout=NS(plan=NS(attempt=NS(source=source))))
        lookup = Mock(return_value=plan)
        material = NS(native_workspace_endpoint=object(), control_uid=983, release_binding_sha256='a'*64)
        with patch.object(readers, 'bind_native_raw_candidate_client') as client:
            read = readers.bind_fresh_control_issue_reader(material=material, read_writable_plan=lookup)
            self.assertIs(read(self.hint), client.return_value.return_value)
            client.return_value.assert_called_once_with(self.hint, source)
            client.assert_called_once_with(endpoint=material.native_workspace_endpoint, control_uid=983,
                                           release_sha256='a'*64, timeout=25)
            lookup.return_value = None
            with self.assertRaisesRegex(Hold, 'fresh_plan_absent'):
                read(self.hint)
            self.assertEqual(client.return_value.call_count, 1)

    def test_stage_reader_authenticates_immutable_locator_and_does_not_pick_paths(self):
        root = Path('/protected/stage-approvals')
        row = {'schema': 'uif.foo-normal-stage-policy-head/1', 'installation_sha256': 'a'*64,
               'issue_id': self.hint.issue_id, 'scope_sha256': self.hint.scope_sha256,
               'policy_sha256': 'c'*64}
        read = readers.bind_foo_stage_policy_head(directory=root, installation_sha256='a'*64)
        with (patch.object(readers, '_protected_directory', return_value=nullcontext(73)) as protected,
              patch.object(readers, '_read_record_at', return_value=wire(row)) as record):
            self.assertEqual(read(self.hint), 'c'*64)
            protected.assert_called_once_with(root, 0)
            record.assert_called_once_with(73, 'head-' + self.hint.issue_id + '.json', 0)
            record.return_value = wire(row | {'policy_path': '/untrusted.json'})
            with self.assertRaisesRegex(Hold, 'stage_policy_head'):
                read(self.hint)
            record.return_value = wire(row | {'scope_sha256': 'd'*64})
            with self.assertRaisesRegex(Hold, 'stage_policy_head'):
                read(self.hint)
            record.return_value = None
            self.assertIsNone(read(self.hint))

    def test_retained_ports_require_original_and_matching_reservation(self):
        from uif.handoff_store import digest
        from uif.stokowski_cloudflare.ordinary_foo_control_site import FooControlMaterial

        material = object.__new__(FooControlMaterial)
        for key, value in {
            'decision_root': Path('/protected/decisions'), 'control_uid': 983,
            'control_identity': object(), 'installation_sha256': 'a' * 64,
        }.items():
            object.__setattr__(material, key, value)
        plan = Mock()
        plan.proof.return_value = {'test': 'original'}
        pin = digest(plan.proof())
        with (patch.object(readers.os, 'geteuid', return_value=983),
              patch('uif.stokowski_control_normal_delivery._read_plan_original',
                    return_value=None) as saved,
              patch('uif.stokowski_cloudflare.native_composition._handoff_directory',
                    return_value=nullcontext(71)) as directory,
              patch('uif.stokowski_cloudflare.native_composition._retained_handoff_bytes',
                    return_value=wire({'body': {'approval_sha256': pin}})) as record):
            ports = readers.bind_foo_normal_control_retained_ports(
                material=material, source_records=Path('/protected/source-originals'))
            self.assertIsNone(ports['read_retained_plan'](self.hint))
            directory.assert_not_called()
            saved.return_value = plan
            self.assertIs(ports['read_retained_plan'](self.hint), plan)
            self.assertEqual(ports['pin_retained_plan'](self.hint), pin)
            self.assertEqual(saved.call_args.args[0], material.decision_root /
                             ('normal-delivery-' + self.hint.issue_id))
            record.return_value = wire({'body': {'approval_sha256': 'd' * 64}})
            with self.assertRaisesRegex(Hold, 'retained_control_reservation'):
                ports['read_retained_plan'](self.hint)
            with patch.object(readers.os, 'geteuid', return_value=1000):
                with self.assertRaisesRegex(Hold, 'retained_control_role'):
                    ports['pin_retained_plan'](self.hint)
