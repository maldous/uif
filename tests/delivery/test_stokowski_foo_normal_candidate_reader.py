from dataclasses import asdict
from hashlib import sha256
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch

from uif import stokowski_foo_normal_candidate_reader as M
from uif.handoff_store import Hold, digest, wire
import test_stokowski_control_normal_delivery as fixture


class NormalCandidateReaderTest(TestCase):
    def test_original_is_read_only_and_retained_mismatch_does_not_fall_back(self):
        f = fixture.NormalDeliveryControlTest()
        f.setUp()
        self.addCleanup(f.doCleanups)
        hint, c = f.p.hint, f.candidate
        admission, src = f.p.admission, f.p.admission.assignment
        public = Mock(BINDING='binding')
        public.read.return_value = asdict(c.binding)
        public.git.return_value = c.candidate_tree
        provider = {'author_workspace_receipt':'exact receipt', 'invocation':'author-original', 'session_id':'session'}
        identity = {'issue_id':hint.issue_id, 'identifier':admission.issue_identifier,
                    'workspace':str(admission.workspace), 'scope':hint.scope_sha256, 'run':1, 'attempt':0,
                    'intent':{'invocation':'author-original'}}
        original = identity | {'disposition':'complete', 'receipt':provider}
        saved = {'binding':asdict(c.binding), 'provider':provider, 'intent':{
            'original_sha256':digest(identity), 'provider_sha256':digest(provider)}}
        route = NS(roles=frozenset({'author'}), repository=src.source.repository,
                   project_id=src.scope.key.project_id, workspace_id=src.scope.key.workspace_id)
        fresh = Mock(side_effect=AssertionError('fresh head used'))
        retained, verify = Mock(return_value=admission), Mock(return_value=True)
        observe = M.bind_foo_normal_candidate_observer(publication=public, read_current_admission=fresh,
            read_retained_admission=retained, read_author_receipt=Mock(return_value=provider),
            resolve_terminal_route=Mock(return_value=route), verify_provider=verify)
        with (patch.object(M, 'ProviderRoute', NS),
              patch.object(M, 'original_for_stage', return_value=original),
              patch.object(M, '_read_original', return_value=wire(saved)) as read,
              patch.object(M, 'restore_native_author_receipt',
                           return_value=NS(workspace_directory=admission.workspace_directory)),
              patch.object(M, 'verify_author_candidate') as checkout):
            result = observe(hint)
            self.assertEqual(result.binding, c.binding)
            self.assertEqual(result.author_terminal_sha256, sha256(b'exact receipt').hexdigest())
            self.assertEqual(read.call_count, 2)
            checkout.assert_called_once()
            verify.return_value = False
            with self.assertRaisesRegex(Hold, 'candidate_original'):
                observe(hint)
            self.assertEqual(read.call_count, 2)
        fresh.assert_not_called()
