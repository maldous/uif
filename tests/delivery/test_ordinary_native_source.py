import os
import sys
from types import SimpleNamespace
from types import ModuleType
import unittest
from unittest.mock import Mock, patch

from uif.effect_authority import Scope, SourcePin
from uif.handoff_store import Hold
from uif.stokowski_cloudflare.native_composition import NativeComposition
from uif.stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinaryIssue
from uif.stokowski_cloudflare.ordinary_completion_recovery import CompletionRecoveryPage
from uif.stokowski_cloudflare.ordinary_native_source import (
    ApprovedNativeScope, NativeEvidenceBroker, bind_live_native_completion_source,
)
from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from uif.quota_handoff import LinearKey


class OrdinaryNativeSourceTest(unittest.TestCase):
    def test_unhydrated_candidate_process_is_held_not_empty(self):
        composition = SimpleNamespace(read_only_completion_inputs=Mock())
        read = bind_live_native_completion_source(native_uid=os.geteuid(), projects=('UIF',),
                                                  composition=composition)
        self.assertEqual(read(1), CompletionRecoveryPage((), held=1))

    def test_live_registry_retains_exact_objects_and_pages_them(self):
        remote = SimpleNamespace(identity=object())
        composition = NativeComposition(remote, '/unused')
        issue = SimpleNamespace(id='issue-1')
        attempt = SimpleNamespace(session_id='attempt-1')
        owner = SimpleNamespace(project_name='UIF', running={issue.id: attempt})
        original = SimpleNamespace(project='UIF', attempt_id='attempt-1')
        grant = SimpleNamespace(attempts=('attempt-1',),
            claim=Mock(return_value=SimpleNamespace(request_id='a' * 64)))
        composition.ordinary_read_only_context = Mock(return_value=(grant, original))

        composition.retain_ordinary_completion_candidate(owner, issue, attempt, grant, original)
        page = composition.read_current_ordinary_completion(1)
        self.assertEqual(page.held, 0)
        self.assertEqual(len(page.items), 1)
        candidate = page.items[0]
        self.assertIs(candidate.owner, owner)
        self.assertIs(candidate.issue, issue)
        self.assertIs(candidate.attempt, attempt)
        self.assertIs(candidate.grant, grant)
        self.assertIs(candidate.original, original)
        self.assertIsNone(page.next_cursor)

    def test_unknown_cursor_is_held(self):
        remote = SimpleNamespace(identity=object())
        composition = NativeComposition(remote, '/unused')
        with self.assertRaisesRegex(Hold, 'ordinary_completion_cursor'):
            composition.read_current_ordinary_completion(1, 'missing')


class NativeEvidenceBrokerTest(unittest.IsolatedAsyncioTestCase):
    async def test_observers_use_live_owner_and_separate_approved_scope(self):
        issue_id = '11111111-1111-1111-1111-111111111111'
        scope = Scope('repository-uif', LinearKey('22222222-2222-2222-2222-222222222222',
                                                   '33333333-3333-3333-3333-333333333333', issue_id))
        source = SourcePin('maldous/uif', 'develop', 'a' * 40, 'b' * 40, 'c' * 40)
        remote = SimpleNamespace(project_scope=Mock(return_value=scope), read_claim=Mock(return_value=None))
        composition = SimpleNamespace(remote=remote)
        hint = OrdinaryAdmissionCandidate('UIF', issue_id, 'd' * 64)
        issue = SimpleNamespace(id=issue_id, identifier='UIF-9', title='Example', description='Detail')

        class Client:
            async def fetch_issue(self, got_id, slug):
                self.got = got_id, slug
                return issue

        client = Client()
        owner = SimpleNamespace(project_name='UIF', _ensure_linear_client=lambda: client,
                                cfg=SimpleNamespace(tracker=SimpleNamespace(project_slug='uif')))
        approved = ApprovedNativeScope(scope, source, 'e' * 64, 2, True)
        broker = NativeEvidenceBroker(composition=composition, projects=('UIF',),
                                      approved_scope=lambda got: approved)
        broker.register_owner(owner)
        publication = ModuleType('stokowski.publication')
        publication.scope = lambda _: 'd' * 64
        stokowski = ModuleType('stokowski')
        stokowski.publication = publication
        hint = OrdinaryAdmissionCandidate('UIF', issue_id, 'd' * 64)
        with patch.dict(sys.modules, {'stokowski': stokowski, 'stokowski.publication': publication}):
            native = await __import__('asyncio').to_thread(broker.observe_native_scope, hint)
            current = await __import__('asyncio').to_thread(broker.observe_authority_issue, hint)
        self.assertEqual(native, {'issue_id': issue_id, 'identifier': 'UIF-9',
                                  'scope_sha256': hint.scope_sha256})
        self.assertIsInstance(current, CurrentOrdinaryIssue)
        self.assertEqual(current.claim_disposition, 'claim_absent')
        remote.project_scope.assert_called_with('UIF', issue_id, source)
