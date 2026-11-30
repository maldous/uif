from dataclasses import replace
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from uif.effect_authority import AuthorityIdentity, Scope, SourcePin
from uif.handoff_store import Hold, digest
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare import control_bootstrap_launcher as launcher
from uif.stokowski_cloudflare.control_bootstrap import ControlBootstrapOriginal
from uif.stokowski_cloudflare.ordinary_grant_caller import FirstOrdinaryGrant


class BootstrapLauncherTest(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        key = LinearKey(*(f'00000000-0000-0000-0000-00000000000{i}' for i in range(1, 4)))
        grant = FirstOrdinaryGrant('grant', Scope('repo-id', key),
            SourcePin('maldous/uif', 'refs/heads/develop', '1' * 40, '1' * 40, '2' * 40),
            'worker', 'attempt', 'd' * 64, 1800000000, 'e' * 64, 4096)
        from hashlib import sha256
        launcher_pin = sha256(Path(launcher.__file__).read_bytes()).hexdigest()
        self.original = ControlBootstrapOriginal('UIF', 2, AuthorityIdentity('authority',
            'a' * 64, 'b' * 64, 'control'), 'c' * 64, launcher_pin, 'f' * 64, grant)
        self.config = dict(schema='uif.control-bootstrap-carrier/1',
            origin='https://authority.example.com', credential_file='/protected/never-read',
            owner_uid=os.getuid(), original_directory=str(self.directory),
            registration_sha256=sha256(self.original.bytes()).hexdigest(),
            original=json.loads(self.original.bytes()))
        self.config_sha256 = digest(self.config)
        self.read = self.enterContext(patch.object(launcher, 'protected_record', return_value=self.config))

    def invoke(self, mode, pin=None):
        return launcher.invoke(mode, config_path='/protected/bootstrap.json',
                               config_sha256=self.config_sha256 if pin is None else pin)

    def test_register_uses_installed_source_bytes_but_no_transport(self):
        with patch.object(launcher, 'AccessTransport', side_effect=AssertionError('transport used')):
            self.assertEqual(self.invoke('register')['status'], 'registered_not_granted')
        self.assertEqual((self.directory / 'control-bootstrap-launcher.py').read_bytes(),
                         Path(launcher.__file__).read_bytes())

    def test_bad_pin_and_unexpected_mode_do_not_create(self):
        with self.assertRaisesRegex(Hold, 'config_changed'):
            self.invoke('register', '0' * 64)
        with self.assertRaisesRegex(Hold, 'launcher_mode'):
            self.invoke('replace')
        self.assertFalse(list(self.directory.iterdir()))

    def test_extra_nested_inputs_refused_even_with_self_consistent_carrier_pin(self):
        self.config['original']['grant']['scope']['unexpected'] = 1
        with self.assertRaisesRegex(Hold, 'original_shape'):
            self.invoke('register', digest(self.config))
        self.assertFalse(list(self.directory.iterdir()))

    def test_mode_dispatch_never_implicitly_invokes_grant(self):
        mock = Mock()
        with patch.object(launcher, 'AccessTransport') as transport, \
                patch.object(launcher, 'FixedControlBootstrap', return_value=mock):
            self.invoke('verify')
            self.invoke('observe')
            mock.verify.assert_called_once()
            mock.observe.assert_called_once()
            mock.grant.assert_not_called()
            transport.assert_called_with('https://authority.example.com', Path('/protected/never-read'))
