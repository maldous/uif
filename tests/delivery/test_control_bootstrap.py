from dataclasses import asdict, replace
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from uif.effect_authority import AuthorityIdentity, Scope, SourcePin
from uif.handoff_store import Hold, digest
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare.control_bootstrap import (
    ControlBootstrapOriginal, FixedControlBootstrap, register_control_bootstrap,
)
from uif.stokowski_cloudflare.ordinary_grant_caller import FirstOrdinaryGrant
from uif.stokowski_cloudflare.remote_authority import AccessTransport, AuthorityUnavailable


class ControlBootstrapTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.action = self.root / 'new-original'
        self.action.mkdir(mode=0o700)
        self.launcher = b'synthetic pinned protected launcher'
        self.control = AuthorityIdentity('authority', 'a' * 64, 'b' * 64, 'control')
        key = LinearKey(*(f'00000000-0000-0000-0000-00000000000{i}' for i in range(1, 4)))
        self.grant = FirstOrdinaryGrant('new-grant', Scope('repo-id', key),
            SourcePin('maldous/uif', 'refs/heads/develop', '1' * 40, '1' * 40, '2' * 40),
            'native', 'new-attempt', 'd' * 64, 1800000000, 'e' * 64, 8192)
        self.original = ControlBootstrapOriginal('UIF', 2, self.control, 'c' * 64,
            sha256(self.launcher).hexdigest(), 'f' * 64, self.grant)
        self.pins = self.pins_for(self.original)
        self.calls = []
        self.role = 'control'
        self.epoch = 2
        self.repository = 'maldous/uif'
        self.reply = None
        self.lost = False
        self.transport = AccessTransport('https://authority.example.com', '/private/never-read')
        self.transport.request = self.request

    def pins_for(self, original):
        return dict(expected_sha256=sha256(original.bytes()).hexdigest(),
                    launcher_bytes=self.launcher, owner_uid=os.getuid())

    def request(self, path, body=None, **kwargs):
        self.calls.append(path)
        if path == '/v1/status':
            return {**asdict(self.control), 'role': self.role, 'coordinator_epoch': self.epoch,
                    'installation_sha256': 'c' * 64, 'commissioned_sha256': 'c' * 64,
                    'stopped': False}
        if path == '/v1/project/read':
            self.assertEqual(body, {'project': 'UIF'})
            k = self.grant.scope.key
            return {'binding': dict(project='UIF', workspace_id=k.workspace_id,
                project_id=k.project_id, repository_id='repo-id', repository=self.repository),
                'evidence_sha256': 'f' * 64}
        if path == '/v1/transition/original':
            self.assertEqual(body['request_id'], self.grant.request_id)
            return self.reply
        self.assertEqual(path, '/v1/grant')
        self.assertEqual(body, self.grant.body())
        if self.lost:
            raise AuthorityUnavailable('lost')
        return {'grant_sha256': digest(body['grant'])}

    def bind(self):
        return FixedControlBootstrap(self.action, self.original, self.transport, **self.pins)

    def register(self, **kwargs):
        return register_control_bootstrap(self.action, self.original, **{**self.pins, **kwargs})

    def test_registers_once_without_authority_then_verifies_without_grant(self):
        old = self.root / 'historical'
        old.write_bytes(b'never replace')
        self.assertEqual(self.register(), self.register())
        self.assertEqual(self.calls, [])
        self.assertEqual(self.bind().verify()['status'], 'verified_not_granted')
        self.assertEqual(self.calls, ['/v1/status', '/v1/project/read'])
        self.assertEqual(old.read_bytes(), b'never replace')
        self.assertFalse((self.action / 'ordinary-grant.original').exists())

    def test_binds_one_exact_grant_and_repeat_observes(self):
        self.register()
        receipt = self.bind().grant()
        self.reply = receipt
        self.assertEqual(self.bind().grant(), receipt)
        self.assertEqual(self.bind().observe(), receipt)
        self.assertEqual(self.calls.count('/v1/grant'), 1)

    def test_lost_ack_does_not_send_twice(self):
        self.register()
        self.lost = True
        for _ in range(2):
            with self.assertRaises(AuthorityUnavailable):
                self.bind().grant()
        self.assertEqual(self.calls.count('/v1/grant'), 1)

    def test_registration_cannot_be_overwritten_even_with_another_matching_pin(self):
        self.register()
        changed = replace(self.original, review_sha256='1' * 64)
        with self.assertRaisesRegex(Hold, 'registration_changed'):
            register_control_bootstrap(self.action, changed, **self.pins_for(changed))
        self.assertEqual(self.calls, [])

    def test_rejects_changed_launcher_and_review_pin_and_wrong_uid(self):
        for changes in (dict(launcher_bytes=b'different'), dict(expected_sha256='a' * 64),
                        dict(owner_uid=os.getuid() + 1)):
            with self.subTest(changes=changes), self.assertRaises(Hold):
                self.register(**changes)
        self.assertEqual(list(self.action.iterdir()), [])

    def test_unregistered_and_linked_custody_cannot_run(self):
        with self.assertRaises(FileNotFoundError):
            self.bind()
        self.register()
        alias = self.root / 'alias'
        alias.symlink_to(self.action)
        with self.assertRaises(Hold):
            register_control_bootstrap(alias, self.original, **self.pins)
        self.assertEqual(self.calls, [])

    def test_stale_epoch_wrong_role_and_changed_repository_refuse_send(self):
        self.register()
        for field, bad in [('epoch', 3), ('role', 'morgan'), ('repository', 'maldous/offmenu')]:
            value = getattr(self, field)
            setattr(self, field, bad)
            with self.subTest(field=field), self.assertRaises(Hold):
                self.bind().grant()
            setattr(self, field, value)
        self.assertNotIn('/v1/grant', self.calls)

    def test_interrupted_registration_finishes_only_the_same_original(self):
        import uif.stokowski_cloudflare.control_bootstrap as m
        publish = m._publish_private_original

        def interrupt(fd, name, raw, **kwargs):
            if name == 'control-bootstrap-launcher.py':
                raise OSError('simulated interruption')
            return publish(fd, name, raw, **kwargs)

        with patch.object(m, '_publish_private_original', interrupt):
            with self.assertRaises(OSError):
                self.register()
        with self.assertRaises(FileNotFoundError):
            self.bind()
        self.assertEqual(self.register()['status'], 'registered_not_granted')
        self.assertEqual(self.bind().verify()['status'], 'verified_not_granted')
        self.assertNotIn('/v1/grant', self.calls)

    def test_installed_launcher_is_independently_read_back(self):
        self.register()
        (self.action / 'control-bootstrap-launcher.py').write_bytes(b'drift')
        with self.assertRaisesRegex(Hold, 'installed_launcher_changed'):
            self.bind()
        with self.assertRaisesRegex(Hold, 'installed_launcher_changed'):
            self.register()
        self.assertEqual(self.calls, [])

    def test_tampered_registration_fails_even_after_binding(self):
        self.register()
        bound = self.bind()
        (self.action / 'control-bootstrap.registration').write_bytes(b'{}')
        with self.assertRaisesRegex(Hold, 'registration_changed'):
            bound.verify()
        self.assertEqual(self.calls, [])


if __name__ == '__main__':
    unittest.main()
