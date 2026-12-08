from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock

from uif.effect_authority import (
    AuthorityIdentity, ClaimFence, Completion, ReleaseReceipt, ReleaseRequest, Scope,
    SourcePin, transition_request_sha256,
)
from uif.handoff_store import digest, wire
from uif.quota_handoff import LinearKey
from uif.stokowski_assess_author_sequel import ApprovedAssessAuthorSequel, bind_assess_author_sequel
from uif.stokowski_cloudflare.remote_authority import NativeAssignment
from uif.stokowski_writable_native_admission import WritableNativeAuthorAdmission


class AssessmentSequelTests(TestCase):
    def setUp(self):
        self.source = SourcePin("maldous/uif", "develop", "1"*40, "2"*40, "3"*40)
        self.key = LinearKey("00000000-0000-4000-8000-000000000001",
                             "ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0",
                             "00000000-0000-4000-8000-000000000003")
        scope = Scope("1447590493", self.key)
        assign = NativeAssignment(scope, self.source, "2"*64, "3"*64, 4, ("author-next",),
                                  expected_grant_sha256="4"*64)
        self.admission = WritableNativeAuthorAdmission("UIF", "UIF-42", assign,
            Path("/var/lib/uif/test/UIF-42"), (1, 2), ("src/one.py",), "5"*64)
        self.identity = AuthorityIdentity("authority", "5"*64, "6"*64, "original-native")
        self.fence = ClaimFence(scope, self.source, "original-native", 3, 1,
                                "assess-lease", "authority", "5"*64, "6"*64)
        self.intent = {"role": "assess", "selected_route": {
            "workspace_id": self.key.workspace_id, "project_id": self.key.project_id,
            "repository": self.source.repository, "roles": ["assess"]}}
        self.admitted = Mock(return_value=self.admission)
        self.raw = Mock()
        self.decision = Mock()
        self.construct = Mock(side_effect=lambda completion: ReleaseRequest(
            self.identity, completion, digest({'release': asdict(completion)})))
        self.released = Mock()
        self.read = bind_assess_author_sequel(
            read_admission=self.admitted, read_control_decision=self.decision,
            read_retained_original=self.raw, historical_release_request=self.construct,
            observe_original_release=self.released)
        self.seal()

    def seal(self, *, fence=None, assess_attempt="assess-first", text="original read-only result"):
        args = {"fence": asdict(fence or self.fence), "attempt_id": assess_attempt, "run": 1,
                "intent_sha256": digest(self.intent), "result_sha256": sha256(text.encode()).hexdigest()}
        body = dict(args, claim_request_id="a"*64, grant_sha256="b"*64)
        request = dict(body, request_id=digest({"schema": "uif.assess-only-attestation/1", **body}))
        retained = wire({"schema": "uif.assess-only-result/1", "control_request": request,
                         "intent": self.intent, "provider_receipt": dict(self.intent, session_id="assess-engine"),
                         "result_text": text})
        completion = Completion(fence or self.fence, True,
            digest({"schema": "uif.assess-only-no-write-completion/1", **args,
                    "report": {"kind": "suppressed"}}))
        release = ReleaseRequest(self.identity, completion, digest({'release': asdict(completion)}))
        self.raw.return_value = retained
        self.decision.return_value = ApprovedAssessAuthorSequel(
            self.admission, sha256(retained).hexdigest(), transition_request_sha256(release))
        self.released.return_value = ReleaseReceipt(
            release.kind, release.request_id, transition_request_sha256(release), completion)

    def relevant(self):
        return self.read("UIF", self.key.issue_id, self.admission.assignment.scope_sha256)

    def test_can_select_only_exact_independent_author_approval_after_release(self):
        self.assertEqual(self.relevant(), self.admission)
        self.assertEqual(self.construct.call_count, 1)
        self.released.assert_called_once_with(ReleaseRequest(
            self.identity, self.released.return_value.completion, self.released.return_value.request_id))
        self.assertEqual(self.admitted.call_count, 2)
        self.assertEqual(self.decision.call_count, 2)

    def test_assessment_result_without_author_decision_never_confers_grant(self):
        self.decision.return_value = None
        self.assertIsNone(self.relevant())
        self.raw.assert_not_called()
        self.released.assert_not_called()

    def test_source_or_attempt_cannot_change_and_reuse_retained_output(self):
        self.seal(fence=replace(self.fence, source=replace(self.source, head="9"*40)))
        self.assertIsNone(self.relevant())
        self.seal(assess_attempt="author-next")
        self.assertIsNone(self.relevant())
        self.released.assert_not_called()

    def test_digest_or_release_absence_holds_without_advancing(self):
        self.raw.return_value += b" "
        self.assertIsNone(self.relevant())
        self.released.assert_not_called()
        self.seal()
        self.released.return_value = None
        self.assertIsNone(self.relevant())
        self.released.assert_called_once()

    def test_admission_changed_during_release_observation_holds(self):
        self.admitted.side_effect = self.admission, replace(self.admission, approved_paths=("src/other.py",))
        self.assertIsNone(self.relevant())
