import json
from hashlib import sha256
from pathlib import Path
import sys
import unittest

from uif.handoff_store import Hold, digest

TOOLS = Path(__file__).resolve().parents[2] / 'tools/delivery'
sys.path.insert(0, str(TOOLS))
from render_ordinary_role_services import render


class OrdinaryRoleServiceRenderingTest(unittest.TestCase):
    def setUp(self):
        self.plan = {
            'schema': 'uif.foo-ordinary-role-services/1',
            'release_binding_sha256': 'a' * 64,
            'installation_sha256': 'b' * 64,
            'stage': '/opt/uif-stokowski/uif1348-ordinary-test',
            'configuration_root': '/etc/uif/ordinary-uif1348',
            'socket_root': '/run/uif-1348-7cf1f8ae',
            'control_credential': '/var/lib/uif-stokowski/idle-upgrade/commissioned-control-v1/authority-access.json',
            'roles': {},
        }
        for role, uid, gid in (('native', 1000, 1000), ('control', 983, 975),
                               ('reviewer', 883, 883), ('writer', 0, 0)):
            site = f'from uif.stokowski_cloudflare.ordinary_foo_{role}_site import get_inputs\n'
            self.plan['roles'][role] = {'uid': uid, 'gid': gid, 'interval': 30,
                'site_sha256': sha256(site.encode()).hexdigest(), 'config_sha256': 'c' * 64}

    def test_uses_staged_package_and_limits_credential_to_control(self):
        files = render(self.plan, expected_sha256=digest(self.plan))
        self.assertNotIn('uif1348-native.service', files)
        selected = json.loads(files['native-selected.json'])
        self.assertEqual(selected['config_sha256'], self.plan['roles']['native']['config_sha256'])
        self.assertEqual(selected['manifest_sha256'], digest(json.loads(files['native-role.json'])))
        self.assertIn(b'review-read.sock', files['native-role.json'])
        self.assertIn(b' -I -S -B /opt/uif-stokowski/uif1348-ordinary-test/ordinary-role-entry.py ',
                      files['uif1348-control.service'])
        self.assertIn(b'/uif1348-ordinary-test/venv/lib/python3.12/site-packages',
                      files['ordinary-role-entry.py'])
        self.assertIn(b'LoadCredential=authority-access.json:', files['uif1348-control.service'])
        self.assertNotIn(b'LoadCredential=', files['uif1348-reviewer.service'])
        self.assertNotIn(b'LoadCredential=', files['uif1348-writer.service'])
        writer = json.loads(files['writer-role.json'])
        self.assertEqual(writer['endpoints']['assignment']['peer_uid'], 983)

    def test_distinct_but_wrong_principal_or_site_cannot_be_bound(self):
        self.plan['roles']['reviewer']['uid'] = 884
        with self.assertRaisesRegex(Hold, 'ordinary_commissioning_principal'):
            render(self.plan, expected_sha256=digest(self.plan))
        self.plan['roles']['reviewer']['uid'] = 883
        self.plan['roles']['reviewer']['site_sha256'] = 'd' * 64
        with self.assertRaisesRegex(Hold, 'ordinary_commissioning_site_pin'):
            render(self.plan, expected_sha256=digest(self.plan))

    def test_review_controller_gets_only_its_native_result_and_reviewer_peers(self):
        self.plan['review_controller'] = {'config_sha256': 'e' * 64}
        files = render(self.plan, expected_sha256=digest(self.plan))
        native = json.loads(files['native-role.json'])
        self.assertEqual(native['schema'], 'uif.ordinary-role-assembly/4')
        self.assertEqual(native['endpoints']['guard-source'], {
            'path': '/run/uif-1348-7cf1f8ae/native/guard-source.sock', 'peer_uid': 879})
        self.assertEqual(json.loads(files['control-role.json'])['schema'], 'uif.ordinary-role-assembly/3')
        self.assertIn(b'User=879\nGroup=879\n', files['uif1348-review-controller.service'])
        self.assertNotIn(b'LoadCredential=', files['uif1348-review-controller.service'])
        lines = files['uif1348-role-directories.conf'].decode().splitlines()
        guard = next(line for line in lines if line.startswith('a /run/uif-1348-7cf1f8ae/controller '))
        self.assertIn('u:883:--x', guard)
        self.assertNotIn('u:983:--x', guard)

    def test_settlement_wakes_are_an_explicit_paired_schema_six_opt_in(self):
        self.plan['review_controller'] = {
            'config_sha256': 'e' * 64, 'native_pool': True, 'settlement_wakes': True,
        }
        files = render(self.plan, expected_sha256=digest(self.plan))
        native = json.loads(files['native-role.json'])
        control = json.loads(files['control-role.json'])
        reviewer = json.loads(files['reviewer-role.json'])
        writer = json.loads(files['writer-role.json'])
        self.assertEqual(native['schema'], 'uif.ordinary-role-assembly/6')
        self.assertEqual(control['schema'], 'uif.ordinary-role-assembly/6')
        self.assertEqual(reviewer['schema'], 'uif.ordinary-role-assembly/3')
        self.assertEqual(writer['schema'], 'uif.ordinary-role-assembly/3')
        self.assertEqual(native['endpoints']['completion-ready'], {
            'path': '/run/uif-1348-7cf1f8ae/native/completion-ready.sock', 'peer_uid': 983})
        self.assertEqual(control['endpoints']['review-ready'], {
            'path': '/run/uif-1348-7cf1f8ae/control/review-ready.sock', 'peer_uid': 883})
        self.plan['review_controller'] = {'config_sha256': 'e' * 64, 'settlement_wakes': True}
        with self.assertRaisesRegex(Hold, 'settlement_wakes'):
            render(self.plan, expected_sha256=digest(self.plan))
