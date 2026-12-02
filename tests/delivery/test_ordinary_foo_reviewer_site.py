from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from uif.effect_authority import AuthorityIdentity
from uif.handoff_store import Hold
from uif.stokowski_cloudflare import ordinary_foo_reviewer_site as site
from uif.stokowski_cloudflare import ordinary_owner_transport
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_cloudflare.ordinary_review_journal import ReviewCustody


class FooReviewerSiteTest(unittest.TestCase):
    def setUp(self):
        identity = AuthorityIdentity('authority', 'a' * 64, 'b' * 64, 'reviewer')
        self.custody = ReviewCustody(Path('/private/reviewer'), identity, 883, 1000)
        self.material = site.FooReviewerMaterial(
            release_binding_sha256='c' * 64, installation_sha256='d' * 64,
            custody=self.custody, profile_sha256='e' * 64, control_uid=983,
            projects=('UIF', 'OffMenu'),
            native_completion_endpoint=OwnerEndpoint(Path('/run/uif/review-read.sock'), 1000),
        )
        self.runner = Mock()
        self.runner.run = Mock()
        self.runner.provenance = Mock()
        self.slot = None

        def register(author):
            self.slot = author

        self.sources = site.FooReviewerSources(
            Mock(), Mock(), self.runner, Mock(), Mock(), Mock(), register,
            lambda: self.slot, Mock(),
        )

    def test_uses_authenticated_native_reader_and_exact_runner_callback_readback(self):
        native_read = Mock()
        with patch.object(site, 'bind_native_completion_page_client', return_value=native_read) as reader:
            inputs = site.build_reviewer_inputs(material=self.material, sources=self.sources)
        self.assertIs(inputs['read_native'], native_read)
        self.assertNotIn('on_retained_verdict', inputs)
        self.assertEqual(reader.call_args.kwargs, {
            'endpoint': self.material.native_completion_endpoint,
            'owner_uid': self.custody.reviewer_uid,
            'release_sha256': self.material.release_binding_sha256,
        })
        author = Mock()
        self.assertIs(inputs['install_decision_callback'](author), author)
        self.assertIs(self.slot, author)

    def test_preserves_narrow_first_guarded_binding_for_reviewer_launcher(self):
        recovery = object()
        sources = site.FooReviewerSources(
            Mock(), Mock(), self.runner, Mock(), Mock(), Mock(), lambda _: None,
            lambda: None, Mock(), first_guarded_recovery=recovery)
        with patch.object(site, 'bind_native_completion_page_client', return_value=Mock()):
            inputs = site.build_reviewer_inputs(material=self.material, sources=sources)
        self.assertIs(inputs['first_guarded_recovery'], recovery)

    def test_rejects_noop_or_substituted_callback_slot(self):
        for registration, readback in ((lambda _: None, lambda: None),
                                       (lambda _: None, lambda: Mock())):
            with self.subTest(readback=readback):
                sources = site.FooReviewerSources(
                    Mock(), Mock(), self.runner, Mock(), Mock(), Mock(), registration, readback, Mock())
                with patch.object(site, 'bind_native_completion_page_client', return_value=Mock()):
                    install = site.build_reviewer_inputs(
                        material=self.material, sources=sources)['install_decision_callback']
                with self.assertRaisesRegex(Hold, 'decision_readback'):
                    install(Mock())

    def test_rejects_old_host_runner_without_real_run_and_provenance_ports(self):
        with self.assertRaisesRegex(Hold, 'site_sources'):
            site.FooReviewerSources(Mock(), Mock(), object(), Mock(), Mock(), Mock(), Mock(), Mock(), Mock())

    def test_optional_pinned_control_wake_forwards_only_retained_signal(self):
        control = OwnerEndpoint(Path('/run/uif/control-review-ready.sock'), 983)
        material = site.FooReviewerMaterial(
            release_binding_sha256='c' * 64, installation_sha256='d' * 64,
            custody=self.custody, profile_sha256='e' * 64, control_uid=983,
            projects=('UIF', 'OffMenu'),
            native_completion_endpoint=OwnerEndpoint(Path('/run/uif/review-read.sock'), 1000),
            control_review_ready_endpoint=control,
        )
        wake = Mock()
        with patch.object(ordinary_owner_transport, 'REVIEWER_DECISION_WAKE', 'wake', create=True), \
             patch.object(ordinary_owner_transport, 'settlement_wake_port', return_value=wake,
                          create=True) as bind, \
             patch.object(site, 'bind_native_completion_page_client', return_value=Mock()):
            inputs = site.build_reviewer_inputs(material=material, sources=self.sources)
        bind.assert_called_once_with(
            endpoint=control, release_sha256=material.release_binding_sha256, kind='wake')
        signal = object()
        inputs['on_retained_verdict'](Mock(signal=signal))
        wake.assert_called_once_with(signal)

    def test_rejects_control_wake_that_is_not_the_current_control_uid(self):
        with self.assertRaisesRegex(Hold, 'site_control_wake'):
            site.FooReviewerMaterial(
                release_binding_sha256='c' * 64, installation_sha256='d' * 64,
                custody=self.custody, profile_sha256='e' * 64, control_uid=983,
                projects=('UIF',),
                native_completion_endpoint=OwnerEndpoint(Path('/run/uif/review-read.sock'), 1000),
                control_review_ready_endpoint=OwnerEndpoint(Path('/run/uif/control.sock'), 879),
            )


if __name__ == '__main__':
    unittest.main()
