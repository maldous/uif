"""Focused fixed-binding checks for the UIF-1353 Control recovery launcher."""
import os
from unittest import TestCase
from unittest.mock import patch

from uif.effect_authority import AuthorityIdentity
from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare import ordinary_foo_historical_control as launcher


def _identity(session):
    return {
        'authority_id': 'authority.example.com',
        'deployment_sha256': 'a' * 64,
        'policy_sha256': 'b' * 64,
        'session_id': session,
    }


def _config():
    return {
        'schema': 'uif.ordinary-foo-historical-control/1',
        'release_binding_sha256': 'c' * 64,
        'installation_sha256': 'd' * 64,
        'coordinator_epoch': 23,
        'control_uid': 983,
        'control_gid': 975,
        'control_identity': _identity('control-session'),
        'authority_origin': 'https://authority.example.com',
        'credential_file': '/run/credentials/uif1353-historical-control.service/authority-access.json',
        'systemd_credential_unit': 'uif1353-historical-control.service',
        'control_manifest': '/etc/uif/ordinary-uif1348/control-role.json',
        'control_manifest_sha256': 'e' * 64,
        'historical_packet_sha256': 'f' * 64,
        'native_completion_endpoint': {
            'path': '/run/uif-1353-review-recovery/native/control-read.sock', 'uid': 1000,
        },
        'reviewer_verdict_endpoint': {
            'path': '/run/uif-1353-review-recovery/reviewer/verdict-read.sock', 'uid': 883,
        },
        'completion_root': '/var/lib/uif-stokowski/ordinary-uif1348/historical-review-bootstrap-20261202',
        'custody': {
            'directory': '/var/lib/uif-role-attempts/review',
            'reviewer': _identity('reviewer-session'),
            'reviewer_uid': 883,
            'native_uid': 1000,
        },
    }


class HistoricalControlConfigTest(TestCase):
    def load(self, record):
        with patch.dict(os.environ, {
            'UIF_FOO_HISTORICAL_CONTROL_CONFIG_SHA256': digest(record),
        }, clear=False), patch.object(launcher, 'protected_record', return_value=record):
            return launcher._config()

    def test_accepts_only_the_fixed_role_and_recovery_endpoints(self):
        config = self.load(_config())
        self.assertEqual((config.control_uid, config.control_gid), (983, 975))
        self.assertEqual(config.native_completion_endpoint.path,
                         launcher._RUNTIME / 'native' / 'control-read.sock')
        self.assertEqual(config.reviewer_verdict_endpoint.path,
                         launcher._RUNTIME / 'reviewer' / 'verdict-read.sock')
        self.assertEqual(config.custody.reviewer,
                         AuthorityIdentity(**_identity('reviewer-session')))

    def test_refuses_a_socket_outside_the_recovery_runtime(self):
        record = _config()
        record['native_completion_endpoint'] = {
            'path': '/run/uif-1348/native/control-read.sock', 'uid': 1000,
        }
        with self.assertRaisesRegex(Hold, 'ordinary_historical_control_endpoint'):
            self.load(record)

    def test_refuses_a_different_service_credential_mount(self):
        record = _config()
        record['credential_file'] = '/run/credentials/other.service/authority-access.json'
        with self.assertRaisesRegex(Hold, 'ordinary_historical_control_config'):
            self.load(record)
