from hashlib import sha256
from unittest import TestCase
from unittest.mock import patch

from uif.handoff_store import Hold, wire
from uif.stokowski_foo_isolation_review import bind_foo_isolation_review


MODULE = 'uif.stokowski_foo_isolation_review.'


class IsolationReviewEnrollmentTests(TestCase):
    def setUp(self):
        self.pin = 'a' * 64
        self.path = '/protected/review-enrollment.json'
        self.request = dict(
            installer_enrollment_sha256=self.pin, installation_sha256='1' * 64,
            operation_sha256='2' * 64, manifest_sha256='3' * 64,
            held_intent_sha256='4' * 64, review_sha256='5' * 64,
            scope='ordinary', reviewer='independent-reviewer', installer='owner',
        )
        self.record = dict(schema='uif.foo-isolation-review-enrollment/1',
            installation_sha256='1' * 64, installer='owner',
            grants=[{key: self.request[key] for key in (
                'review_sha256', 'operation_sha256', 'manifest_sha256',
                'held_intent_sha256', 'scope', 'reviewer', 'installer')}])
        self.reader = self.enterContext(patch(MODULE + '_read', side_effect=self.read))

    def read(self, path, pin):
        self.assertEqual(str(path), self.path)
        self.assertEqual(pin, self.pin)
        return wire(self.record)

    def verifier(self):
        return bind_foo_isolation_review(enrollment_path=self.path,
                                         enrollment_sha256=self.pin)

    def test_enrolled_ordinary_review_is_accepted(self):
        self.assertTrue(self.verifier()(self.request))

    def test_exact_review_pin_and_operation_are_bound(self):
        for key in ('review_sha256', 'operation_sha256', 'manifest_sha256',
                    'held_intent_sha256'):
            request = dict(self.request, **{key: 'f' * 64})
            with self.subTest(key=key), self.assertRaisesRegex(Hold, 'unenrolled'):
                self.verifier()(request)

    def test_bootstrap_self_review_is_only_the_exact_enrolled_grant(self):
        self.request.update(scope='bootstrap-isolation', reviewer='owner')
        self.record['grants'][0].update(scope='bootstrap-isolation', reviewer='owner')
        self.assertTrue(self.verifier()(self.request))
        with self.assertRaisesRegex(Hold, 'unenrolled'):
            self.verifier()(dict(self.request, review_sha256='f' * 64))

    def test_ordinary_self_review_and_unenrolled_identity_are_refused(self):
        request = dict(self.request, reviewer='owner')
        with self.assertRaisesRegex(Hold, 'scope'):
            self.verifier()(request)
        with self.assertRaisesRegex(Hold, 'unenrolled'):
            self.verifier()(dict(self.request, reviewer='someone-else'))

    def test_duplicate_review_grant_and_record_drift_are_refused(self):
        self.record['grants'].append(dict(self.record['grants'][0]))
        with self.assertRaisesRegex(Hold, 'duplicate'):
            self.verifier()(self.request)
        self.record['grants'].pop()
        self.record['installation_sha256'] = 'f' * 64
        with self.assertRaisesRegex(Hold, 'enrollment'):
            self.verifier()(self.request)
