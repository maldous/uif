from dataclasses import replace
from pathlib import Path
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare import ordinary_admin_assess as admin
from uif.stokowski_cloudflare import ordinary_control_launch as launch
from uif.stokowski_cloudflare import ordinary_owner_transport as ports
from uif.stokowski_cloudflare.ordinary_admission_evidence import ApprovedOrdinaryAdmission


class ExplicitAssessAdmissionTest(unittest.TestCase):
    hint = ports.AssessAdmissionHint('00000000-0000-4000-8000-000000000078', 'f' * 64, 'attempt-1')
    candidate = ports.OrdinaryAdmissionCandidate('UIF', hint.issue_id, hint.scope_sha256)

    def setUp(self):
        self.plan = SimpleNamespace(project='UIF', stage='assess', read_paths=(),
                                   attempt=SimpleNamespace(attempts=(self.hint.attempt_id,)))
        self.grant = SimpleNamespace(attempt_id=self.hint.attempt_id)
        self.entry = ApprovedOrdinaryAdmission(self.plan, self.grant, Path('/protected/work'),
                                               'd' * 64, 'e' * 64)
        self.explicit = Mock(return_value=self.entry)
        self.standing = Mock(return_value=object())
        self.resolve, self.scope = launch.bind_explicit_assess_admission(
            read_explicit=self.explicit, ordinary_resolver=self.standing)

    def test_exact_explicit_original_and_context_reset(self):
        with self.scope(self.hint) as candidate:
            self.assertEqual(candidate, self.candidate)
            self.assertIs(self.resolve(candidate), self.entry)
        self.standing.assert_not_called()
        self.assertIs(self.resolve(self.candidate), self.standing.return_value)

    def test_never_falls_back_to_standing_when_explicit_plan_absent(self):
        self.explicit.return_value = None
        with self.assertRaisesRegex(Hold, 'approval_absent_or_changed'), self.scope(self.hint):
            self.fail('unapproved admission entered reconciliation')
        self.standing.assert_not_called()

    def test_reject_non_assess_plan_and_different_attempt(self):
        self.explicit.return_value = replace(self.entry, plan=SimpleNamespace(
            **{**vars(self.plan), 'stage': 'investigate'}))
        with self.assertRaises(Hold), self.scope(self.hint):
            self.fail('investigate plan entered Assess')
        self.explicit.return_value = self.entry
        with self.assertRaises(Hold), self.scope(replace(self.hint, attempt_id='attempt-2')):
            self.fail('different attempt entered Assess')
        self.standing.assert_not_called()

    def test_refreshed_different_original_is_rejected_before_effect(self):
        with self.scope(self.hint) as candidate:
            with self.assertRaisesRegex(Hold, 'scope_changed'):
                self.resolve(replace(candidate, scope_sha256='a' * 64))
            self.explicit.return_value = replace(self.entry, approved_workspace_sha256='a' * 64)
            with self.assertRaisesRegex(Hold, 'approval_absent_or_changed'):
                self.resolve(candidate)

    def test_transport_keeps_admin_packet_separate_and_checks_release(self):
        release = 'a' * 64
        raw = ports._packet(ports._ASSESS_ADMISSION, release, self.hint)
        assess, ordinary = Mock(), Mock()
        conn = Mock(family=ports.socket.AF_UNIX, type=ports.socket.SOCK_STREAM)
        conn.__enter__ = Mock(return_value=conn)
        conn.__exit__ = Mock(return_value=False)
        ingress = ports.owner_ingress(kind=ports._ADMISSION, native_uid=1000, release_sha256=release,
                                     receive=ordinary, assess_consume=assess)
        with patch.object(ports, '_read_deadline', return_value=raw), \
             patch.object(ports, '_peer_equals') as authenticate:
            ingress(conn)
            authenticate.assert_called_once_with(conn, 1000)
        assess.assert_called_once_with(self.hint)
        ordinary.assert_not_called()
        conn.sendall.assert_called_once_with(ports._ACK)
        with self.assertRaises(Hold):
            ports._hint(raw, ports._ASSESS_ADMISSION, 'b' * 64)

    def test_cli_uses_pinned_enrolled_control_endpoint_only(self):
        manifest = Path('/protected/control.json')
        record = {'schema': 'uif.ordinary-role-assembly/7', 'role': 'control', 'uid': 983,
                  'release_sha256': 'b' * 64,
                  'endpoints': {'admission': {'path': '/run/protected/admit.sock', 'peer_uid': 1000}}}
        with patch.object(admin, 'protected_record', return_value=record), \
             patch.object(admin.os, 'getuid', return_value=1000), \
             patch.object(admin.os, 'geteuid', return_value=1000), \
             patch.object(admin, 'request_assess_admission') as notify:
            admin.notify_from_control_manifest(manifest=manifest, manifest_sha256=digest(record),
                                               hint=self.hint)
            notify.assert_called_once_with(endpoint=ports.OwnerEndpoint(
                Path('/run/protected/admit.sock'), 983), release_sha256='b' * 64, hint=self.hint)
            with self.assertRaises(Hold):
                admin.notify_from_control_manifest(manifest=manifest, manifest_sha256='a' * 64,
                                                   hint=self.hint)
            notify.assert_called_once()


if __name__ == '__main__':
    unittest.main()
