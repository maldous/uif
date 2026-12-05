from dataclasses import asdict
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from uif.effect_authority import AuthorityIdentity
from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare import review_profile_bootstrap as launcher
from uif.stokowski_cloudflare.ordinary_guarded_evaluator import GuardedEvaluatorProfile


class ReviewerProfileBootstrapTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        profile = GuardedEvaluatorProfile(os.getuid(), 'a'*64, 'b'*64, 'c'*64, 'd'*64,
                                          'e'*64, str(self.root), str(self.root), 'approved', 'medium')
        self.config = dict(schema='uif.review-profile-bootstrap/1',
            reviewer=asdict(AuthorityIdentity('authority', '1'*64, '2'*64, 'review')),
            reviewer_uid=os.getuid(), native_uid=os.getuid()+1, directory=str(self.root),
            profile={'schema': 'uif.ordinary-guarded-evaluator/1', **asdict(profile)},
            profile_sha256=profile.fingerprint())
        self.pin = digest(self.config)
        self.enterContext(patch.object(launcher, 'protected_record', return_value=self.config))

    def invoke(self, mode, pin=None):
        return launcher.invoke(mode, config_path='/protected/reviewer.json',
                               config_sha256=self.pin if pin is None else pin)

    def test_register_and_independently_verify_exact_profile(self):
        with self.assertRaises(FileNotFoundError):
            self.invoke('verify')
        self.assertEqual(self.invoke('register')['status'], 'registered_not_evaluated')
        self.assertEqual(self.invoke('verify'), {'profile_sha256': self.config['profile_sha256'],
                                                'status': 'verified_not_evaluated'})

    def test_invalid_pin_or_mode_creates_nothing(self):
        with self.assertRaisesRegex(Hold, 'config_changed'):
            self.invoke('register', '0'*64)
        with self.assertRaisesRegex(Hold, 'bootstrap_mode'):
            self.invoke('evaluate')
        self.assertFalse(list(self.root.iterdir()))

    def test_self_consistent_carrier_still_checks_profile_pin(self):
        self.config['profile']['effort'] = 'low'
        with self.assertRaisesRegex(Hold, 'profile_changed'):
            self.invoke('register', digest(self.config))
        self.assertFalse(list(self.root.iterdir()))

    def test_verification_cannot_enroll_either_role_callback(self):
        self.invoke('register')
        stored, = self.root.iterdir()
        before = stored.read_bytes()
        with patch.object(launcher, 'register_guarded_profile') as register:
            for field in ('stock_author', 'guarded_review', 'evaluate', 'observe_terminal'):
                with self.subTest(field=field):
                    self.config[field] = 'fixture-role-entry-point'
                    with self.assertRaisesRegex(Hold, 'config_changed'):
                        self.invoke('verify', digest(self.config))
                    del self.config[field]
            with self.assertRaisesRegex(Hold, 'bootstrap_mode'):
                self.invoke('enroll')
            self.assertEqual(self.invoke('verify')['status'], 'verified_not_evaluated')
            register.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [stored])
        self.assertEqual(stored.read_bytes(), before)
