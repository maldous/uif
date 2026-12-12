from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import unittest
from unittest.mock import patch

from uif.handoff_store import Hold, digest

PATH = Path(__file__).resolve().parents[2] / 'tools/delivery/render_ordinary_owner_ports.py'
SPEC = spec_from_file_location('role_client_renderer', PATH)
render = module_from_spec(SPEC)
SPEC.loader.exec_module(render)


class OwnerClientRenderTest(unittest.TestCase):
    def setUp(self):
        self.data = dict(schema='uif.ordinary-owner-client-binding/1',
            unit='fixture.service', stage='uif-fixture', source_head='a'*40,
            source_tree='b'*40, roster_sha256='c'*64,
            admission={'path':'/run/fixture/admission.sock','uid':900},
            completion={'path':'/run/fixture/completion.sock','uid':900},
            reviewer={'path':'/run/fixture/reviewer.sock','uid':883})
        self.path = Path('/etc/fixture/owner-binding.json')

    def test_forward_member_pins_exact_wiring_and_has_independent_reviewer(self):
        pin = digest(self.data)
        with patch.object(render,'protected_record',return_value=self.data):
            member, evidence = render.render(self.path, expected_sha256=pin)
        code = {}
        with patch('uif.stokowski_cloudflare.ordinary_owner_transport.native_owner_ports') as mount:
            exec(compile(member, 'fixture-member', 'exec'), code)
            build = code['build_ports']
            with self.assertRaises(Hold):
                build(unit='other.service', stage='uif-fixture')
            mount.assert_not_called()
            self.assertIs(build(unit='fixture.service', stage='uif-fixture'),mount.return_value)
        self.assertEqual(mount.call_args.kwargs['release_sha256'],pin)
        self.assertEqual(mount.call_args.kwargs['reviewer'].uid,883)
        self.assertTrue(evidence['configured_not_installed'])

    def test_refuses_changed_pin_and_shared_control_reviewer(self):
        pin = digest(self.data)
        self.data['reviewer']['uid'] = 900
        with patch.object(render,'protected_record',return_value=self.data):
            with self.assertRaisesRegex(Hold,'binding_pin'):
                render.render(self.path, expected_sha256=pin)
            with self.assertRaisesRegex(Hold,'review_independence'):
                render.render(self.path, expected_sha256=digest(self.data))

    def test_batch_is_selected_by_the_same_protected_member_pin(self):
        original_pin = digest(self.data)
        self.data['candidate_batch'] = True
        with patch.object(render, 'protected_record', return_value=self.data):
            with self.assertRaisesRegex(Hold, 'binding_pin'):
                render.render(self.path, expected_sha256=original_pin)
            member, _ = render.render(self.path, expected_sha256=digest(self.data))
        self.assertIn(b'candidate_batch=True', member)


    def test_fresh_selection_comes_from_pinned_configuration(self):
        old = digest(self.data)
        self.data['fresh_issue_selection'] = {'project': 'UIF', 'ready_aliases': ['Ready']}
        with patch.object(render, 'protected_record', return_value=self.data):
            with self.assertRaisesRegex(Hold, 'binding_pin'):
                render.render(self.path, expected_sha256=old)
            member, _ = render.render(self.path, expected_sha256=digest(self.data))
            self.assertIn(b"FooFreshIssueSelection(project='UIF', ready_aliases=('Ready',))", member)
            self.data['fresh_issue_selection']['ready_aliases'] = 'Ready'
            with self.assertRaisesRegex(Hold, 'fresh_selection'):
                render.render(self.path, expected_sha256=digest(self.data))
