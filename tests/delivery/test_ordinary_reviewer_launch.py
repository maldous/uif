from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from unittest.mock import Mock, patch

from uif.effect_authority import AuthorityIdentity
from uif.handoff_store import Hold
from uif.stokowski_cloudflare.ordinary_evaluator_receipts import GuardedEvaluatorReservation
from uif.stokowski_cloudflare import ordinary_reviewer_launch as launcher
from uif.stokowski_cloudflare.ordinary_role_assembly import EnrolledAssembly
from uif.stokowski_cloudflare.ordinary_review_journal import ReviewCustody
from uif.stokowski_cloudflare.ordinary_review_worker import FirstGuardedRecoveryBinding, ReviewEvaluationRequest

import test_ordinary_review_evidence as fixtures


class ReviewerLaunchTest(unittest.TestCase):
    def setUp(self):
        self.release = "a" * 64
        self.installation = "b" * 64
        self.custody = ReviewCustody(
            Path("/private/reviewer"),
            AuthorityIdentity("authority", "c" * 64, "d" * 64, "reviewer"),
            883, 1000,
        )
        self.assembly = EnrolledAssembly(
            "reviewer", 883, 883, self.release, self.installation,
            tuple((name, Mock()) for name in (
                "review", "terminal-receipt", "verdict-read")),
            "uif.ordinary-role-assembly/3",
            tuple(sorted({"review": 1000, "terminal-receipt": 883,
                          "verdict-read": 983}.items())),
        )
        self.adapters = dict(
            assembly=self.assembly, release_binding_sha256=self.release,
            installation_sha256=self.installation, custody=self.custody,
            profile_sha256="e" * 64, control_uid=983,
            projects=("UIF", "OffMenu"), read_native=Mock(),
            resolve_launch=Mock(), read_projection=Mock(),
            install_decision_callback=Mock(side_effect=lambda author: author), host_runner=Mock(),
            prepare_guarded=Mock(), resolve_current=Mock(), stop=Mock(),
            resource_check=Mock(), recover_guarded=Mock(),
        )

    def _bindings(self, *, reserve=None, publish=None):
        profile = Mock()
        profile.fingerprint.return_value = self.adapters["profile_sha256"]
        reservation = Mock()
        reservation.request = Mock()
        return dict(
            profile=profile,
            reserve=reserve or Mock(return_value=(reservation, True)),
            resolve=Mock(),
            publish=publish or Mock(return_value=None), guarded=Mock(), review=Mock(),
            terminal_ingress=Mock(), terminal_observe=Mock(), review_ingress=Mock(),
            verdict_ingress=Mock(), recovery=Mock(),
        )

    @contextmanager
    def _patches(self, b, *, worker=None):
        patches = (
            patch.object(launcher, "read_registered_guarded_profile", return_value=b["profile"]),
            patch.object(launcher, "verify_registered_guarded_runner"),
            patch.object(launcher, "bind_guarded_evaluator_receipts",
                         return_value=(b["terminal_ingress"], b["terminal_observe"])),
            patch.object(launcher, "bind_same_role_no_write_evaluator",
                         return_value=(b["reserve"], b["resolve"], Mock(), b["publish"])),
            patch.object(launcher, "bind_guarded_evaluator", return_value=(b["guarded"], Mock())),
            patch.object(launcher, "bind_ordinary_review_worker",
                         side_effect=worker if worker else None,
                         return_value=None if worker else b["review"]),
            patch.object(launcher, "bind_independent_review_ingress", return_value=b["review_ingress"]),
            patch.object(launcher, "bind_reviewer_verdict_read_ingress", return_value=b["verdict_ingress"]),
            patch.object(launcher, "bind_reviewer_completion_recovery", return_value=b["recovery"]),
        )
        with ExitStack() as stack:
            yield tuple(stack.enter_context(item) for item in patches)

    def test_composes_guarded_reservation_explicit_decision_and_split_ports(self):
        b = self._bindings()
        with self._patches(b) as p:
            ports, tick = launcher.build_reviewer_role_ports(**self.adapters)

        self.assertEqual(ports, {"review": b["review_ingress"],
                                 "terminal-receipt": b["terminal_ingress"],
                                 "verdict-read": b["verdict_ingress"]})
        self.assertIs(tick, b["recovery"])
        self.assertEqual(p[3].call_args.kwargs["binding_sha256"], self.release)
        self.adapters["install_decision_callback"].assert_called_once()
        self.assertIs(p[4].call_args.kwargs["observe_guarded"], b["terminal_observe"])

    def test_passes_optional_retained_wake_hook_to_worker_without_adding_a_port(self):
        b = self._bindings()
        wake = Mock()
        with self._patches(b) as p:
            ports, _ = launcher.build_reviewer_role_ports(**self.adapters, on_retained_verdict=wake)
        self.assertEqual(set(ports), {'review', 'terminal-receipt', 'verdict-read'})
        self.assertIs(p[5].call_args.kwargs['on_retained_verdict'], wake)

    def test_submit_reserves_before_running_guard_and_publishes_only_afterward(self):
        request, current = Mock(), Mock()
        reservation = Mock(request=request)
        b = self._bindings(reserve=Mock(return_value=(reservation, True)))
        captured = {}

        def bind_worker(**kwargs):
            captured.update(kwargs)
            return Mock()

        with self._patches(b, worker=bind_worker):
            launcher.build_reviewer_role_ports(**self.adapters)

        self.assertIsNone(captured["submit_evaluation"](request, current))
        b["guarded"].assert_called_once_with(request, current)
        b["publish"].assert_called_once_with(request)

    def test_terminal_failure_cannot_infer_a_verdict(self):
        request, current = Mock(), Mock()
        reservation = Mock(request=request)
        b = self._bindings(reserve=Mock(return_value=(reservation, True)),
                           publish=Mock(side_effect=Hold("terminal missing")))
        captured = {}

        def bind_worker(**kwargs):
            captured.update(kwargs)
            return Mock()

        with self._patches(b, worker=bind_worker):
            launcher.build_reviewer_role_ports(**self.adapters)

        with self.assertRaisesRegex(Hold, "terminal missing"):
            captured["submit_evaluation"](request, current)
        b["guarded"].assert_called_once_with(request, current)

    def test_reserved_prefork_continues_once_and_only_after_exact_absence(self):
        case = fixtures.OrdinaryReviewEvidenceTest()
        case.setUp()
        request = ReviewEvaluationRequest('f' * 64, '2' * 64, case.signal,
                                          self.custody.reviewer, self.adapters['profile_sha256'])
        b = self._bindings()
        b['resolve'].return_value = GuardedEvaluatorReservation(request, 'existing-run')
        self.adapters['stop'].return_value = False
        observe_original = Mock(side_effect=[False, True, True, True])
        resume = Mock(side_effect=OSError('unknown reply'))
        with TemporaryDirectory() as temp, self._patches(b) as patches:
            custody = replace(self.custody, directory=Path(temp))
            launcher.build_reviewer_role_ports(**{**self.adapters, 'custody': custody},
                observe_reserved_prefork=observe_original, resume_reserved_prefork=resume)
            recover = patches[5].call_args.kwargs['resume_reserved_evaluation']
            marker = Path(temp) / (request.original_id + '.guarded-prefork-resume')
            recover(request, '1' * 64)
            self.assertFalse(marker.exists())
            resume.assert_not_called()
            with self.assertRaises(OSError):
                recover(request, '1' * 64)
            self.assertTrue(marker.is_file())
            recover(request, '1' * 64)
            with self.assertRaisesRegex(Hold, 'original_handoff_bytes_changed'):
                recover(request, '3' * 64)

        resume.assert_called_once_with(request)
        b['reserve'].assert_not_called()
        b['guarded'].assert_not_called()
        b['publish'].assert_not_called()

    def test_refuses_wrong_candidate_assembly_before_connecting_adapters(self):
        self.adapters["assembly"] = EnrolledAssembly(
            "reviewer", 883, 883, "f" * 64, self.installation,
            self.assembly.endpoints, "uif.ordinary-role-assembly/3",
            self.assembly.peer_uids,
        )
        with patch.object(launcher, "read_registered_guarded_profile") as profile:
            with self.assertRaisesRegex(Hold, "reviewer_launch_binding"):
                launcher.build_reviewer_role_ports(**self.adapters)
        profile.assert_not_called()

    def test_refuses_noop_or_different_callback_readback(self):
        b = self._bindings()
        for installed in (None, object()):
            with self.subTest(installed=installed):
                self.adapters["install_decision_callback"] = Mock(return_value=installed)
                with self._patches(b):
                    with self.assertRaisesRegex(Hold, "decision_callback"):
                        launcher.build_reviewer_role_ports(**self.adapters)

    def test_observe_recovers_retained_event_before_publish(self):
        b = self._bindings()
        captured = {}
        def worker(**kwargs):
            captured.update(kwargs)
            return Mock()
        with self._patches(b, worker=worker):
            launcher.build_reviewer_role_ports(**self.adapters)
        request = Mock()
        captured['observe_evaluation'](request)
        self.adapters['recover_guarded'].assert_called_once_with(request)
        b['publish'].assert_called_once_with(request)

    def test_first_guarded_recovery_observes_before_any_pool_publication(self):
        b = self._bindings()
        captured = {}
        self.adapters['recover_guarded'].return_value = None
        request = Mock()
        recovery = FirstGuardedRecoveryBinding(
            AuthorityIdentity('owner', '1'*64, '2'*64, 'trusted-owner'), Mock(), Mock(), request.original_id)

        def worker(**kwargs):
            captured.update(kwargs)
            return Mock()

        with self._patches(b, worker=worker):
            launcher.build_reviewer_role_ports(**self.adapters, first_guarded_recovery=recovery)
        self.assertIsNone(captured['observe_evaluation'](request))
        self.assertIs(captured['first_guarded_recovery'], recovery)
        self.adapters['recover_guarded'].assert_called_once_with(request)
        b['publish'].assert_not_called()
        self.adapters['resolve_launch'].assert_not_called()

    def test_first_guarded_recovery_does_not_hold_an_unrelated_review_observation(self):
        b = self._bindings()
        captured = {}
        self.adapters['recover_guarded'].return_value = None
        recovery = FirstGuardedRecoveryBinding(
            AuthorityIdentity('owner', '1'*64, '2'*64, 'trusted-owner'), Mock(), Mock(), 'exact-original')

        def worker(**kwargs):
            captured.update(kwargs)
            return Mock()

        with self._patches(b, worker=worker):
            launcher.build_reviewer_role_ports(**self.adapters, first_guarded_recovery=recovery)
        request = Mock(original_id='ordinary-other')
        captured['observe_evaluation'](request)
        b['publish'].assert_called_once_with(request)

    def test_first_guarded_recovery_reconciles_existing_guard_before_publish(self):
        b = self._bindings()
        captured = {}
        recovered = object()
        self.adapters['recover_guarded'].return_value = recovered
        request = Mock()
        recovery = FirstGuardedRecoveryBinding(
            AuthorityIdentity('owner', '1'*64, '2'*64, 'trusted-owner'), Mock(), Mock(), request.original_id)

        def worker(**kwargs):
            captured.update(kwargs)
            return Mock()

        with self._patches(b, worker=worker):
            launcher.build_reviewer_role_ports(**self.adapters, first_guarded_recovery=recovery)
        captured['observe_evaluation'](request)
        self.adapters['recover_guarded'].assert_called_once_with(request)
        b['publish'].assert_called_once_with(request)


if __name__ == "__main__":
    unittest.main()
