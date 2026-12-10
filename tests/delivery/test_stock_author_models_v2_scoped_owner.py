"""Coding-class scope projection and retained effect-time owner inputs, no turns."""
from copy import deepcopy
import importlib.util
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock,patch

from uif.handoff_store import Hold,digest

PATH=Path(__file__).resolve().parents[2]/'tools/delivery/stock_author_models_v2_scoped_owner.py'
spec=importlib.util.spec_from_file_location('stock_v2_scoped_owner_test',PATH)
owner=importlib.util.module_from_spec(spec);spec.loader.exec_module(owner)

class ScopedModelOwnerTests(unittest.TestCase):
    def setUp(self):
        self.metadata=dict(client_build_sha256='1'*64,account_sha256='2'*64,credential_epoch_sha256='3'*64,
            service='existing-private.service',model='model-a')
        self.evidence=dict(schema='uif.stock-coding-model-metadata/1',source='authenticated-same-private-account-model/list',
            ordinary_usage_allowed=True,thread_operations=0,turn_operations=0,
            **{key:self.metadata[key] for key in ('client_build_sha256','account_sha256','credential_epoch_sha256')},
            models=[dict(id='model-a',model='model-a',hidden=False,description='Provider model for coding',
                inputModalities=['text'],defaultReasoningEffort='medium',
                supportedReasoningEfforts=[dict(reasoningEffort='medium')])])
        self.rows=owner.coding_class_qualifications(self.evidence,self.metadata)
        self.policy=dict(private_policy_sha256='4'*64,model_qualifications=self.rows)
    def build(self,**extra):
        self.dynamic=NS(sender_ports=NS(enrollment=object(),prepare_release=Mock(),read_terminal_route=Mock()),
            models=NS(routes=()),read_author=Mock(),read_author_original=Mock(),read_candidate=Mock())
        self.previous=NS(sender_ports=NS(prepare_release=Mock(),read_terminal_route=Mock()),read_author=Mock(),
            read_author_original=Mock(),read_candidate=Mock())
        self.recipe=NS(build_stock_sender_owner_v2=Mock(return_value=self.dynamic))
        self.previous_module=NS(build_stock_sender_owner=Mock(return_value=self.previous))
        self.private=NS(RELEASE='existing-private',POLICY_SHA='4'*64,bind_private_stock_policy=Mock())
        self.retained=Mock();self.read=Mock();self.continue_=Mock()
        with patch.object(owner,'protected_record',side_effect=[self.metadata,self.evidence,self.policy]),\
             patch.object(owner,'_source') as source,\
             patch.object(owner,'_module',side_effect=[self.private,self.recipe,self.previous_module]) as modules,\
             patch('subprocess.check_output',side_effect=AssertionError('No process effect')):
            result=owner.build_stock_sender_owner(composition=NS(),model_policy_path=Path('/model-policy'),
                model_policy_sha256=digest(self.policy),qualification_path=Path('/qualification'),
                qualification_sha256=digest(self.evidence),read_control_decision=self.read,
                observe_retained_workspace=self.retained,read_continuation=self.continue_,**extra)
            self.sources=source.call_args_list;self.modules=modules.call_args_list
            return result
    def test_only_provider_coding_text_reasoning_class_gets_general_author_capability(self):
        for change in ({'description':'visual understanding and computer use'}, {'inputModalities':['image']},
                       {'defaultReasoningEffort':'unknown'}, {'hidden':True}, {'model':'alias'}):
            with self.subTest(change=change):
                evidence=deepcopy(self.evidence);evidence['models'][0].update(change)
                with self.assertRaises(Hold):owner.coding_class_qualifications(evidence,self.metadata)
        self.assertEqual(self.rows['model-a']['capabilities'],['author-general-coding'])
    def test_model_name_does_not_qualify_and_duplicate_identity_is_held(self):
        self.evidence['models'][0].update(id='coding-model',model='coding-model',description='Faster responses')
        with self.assertRaises(Hold):owner.coding_class_qualifications(self.evidence,self.metadata)
        self.evidence['models']*=2
        with self.assertRaises(Hold):owner.coding_class_qualifications(self.evidence,self.metadata)
    def test_foreign_account_epoch_or_unverified_metadata_never_qualifies(self):
        for change in ({'account_sha256':'9'*64},{'credential_epoch_sha256':'9'*64},
                {'ordinary_usage_allowed':False},{'source':'untrusted-list'},{'turn_operations':1}):
            with self.subTest(change=change):
                evidence={**self.evidence,**change}
                with self.assertRaises(Hold):owner.coding_class_qualifications(evidence,self.metadata)
    def test_current_physical_scope_policy_and_explicit_retained_observer_forwarded(self):
        self.build()
        options=self.recipe.build_stock_sender_owner_v2.call_args.kwargs
        self.assertIs(options['observe_workspace'],self.retained)
        self.assertIs(options['read_control_decision'],self.read)
        self.assertIs(options['read_continuation'],self.continue_)
        self.assertEqual(self.modules[0].args,(owner.PRIVATE_POLICY,owner.PRIVATE_POLICY_SHA))
        self.assertEqual(self.sources[0].args,(owner.ENROLLED_SENDER,owner.ENROLLED_SENDER_SHA))
        self.assertIn('scope-v1',str(self.modules[0].args[0]))
    def test_visibility_cannot_widen_the_pinned_coding_class_policy(self):
        self.policy['model_qualifications']={**self.rows,'unqualified':self.rows['model-a']}
        with self.assertRaises(Hold):self.build()
    def test_wrong_physical_private_policy_is_held(self):
        self.policy['private_policy_sha256']='9'*64
        with self.assertRaises(Hold):self.build()

class RetainedPreviousOwnerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from uif.provider_discovery import NormalProviderDiscovery
        from uif.stokowski_dynamic_roster import QualifiedModelRoster
        from uif.stokowski_mixed_routing import MixedRoutingRelease
        from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner
        from unittest.mock import AsyncMock
        self.base=MixedRoutingRelease(NormalProviderDiscovery((),clock=lambda:100.,interval=10,timeout=5),
            OrdinaryRouteOwner(Path('/native'),'workspace','project','maldous/uif','a'*40,()),
            model_roster=QualifiedModelRoster(clock=lambda:100.))
        self.previous=NS(sender_ports=NS(prepare_release=Mock(return_value=self.base),
            read_terminal_route=Mock(return_value=None)),read_author=AsyncMock(return_value='actual-v1-port'),
            read_author_original=AsyncMock(return_value='actual-v1-original'),read_candidate=Mock(return_value='v1-candidate'))
        self.dynamic=NS(sender_ports=NS(enrollment=object(),prepare_release=Mock(return_value=self.base),
            read_terminal_route=Mock(return_value=None)),read_author=AsyncMock(return_value=None),
            read_author_original=AsyncMock(return_value='actual-v2-original'),read_candidate=Mock(return_value='v2-candidate'),
            models=NS(routes=(NS(route_id='v2-route',client='codex',model='model-a'),)))
        self.record={'uif1359_ordinary_author_original':{'intent':{
            'route_id':'canary-stock-author-model-a','client':'codex','model':'model-a'}}}
        reader=patch('uif.stokowski_trial_original.read_settlement',side_effect=lambda *_:self.record)
        reader.start();self.addCleanup(reader.stop)
        self.combined=owner._retain_previous_owner(self.dynamic,self.previous,{'model':'model-a'})
        self.combined.sender_ports.prepare_release(self.base,Mock())
    async def test_v1_preparation_uses_an_isolated_unscheduled_roster_only(self):
        previous_base=self.previous.sender_ports.prepare_release.call_args.args[0]
        self.assertIsNot(previous_base.model_roster,self.base.model_roster)
        self.assertIs(self.dynamic.sender_ports.prepare_release.call_args.args[0],self.base)
        self.assertIs(self.combined.models,self.dynamic.models)
        self.assertEqual(self.base.model_roster._sources,{})
    async def test_existing_v1_original_and_candidate_use_actual_previous_readers(self):
        request=NS(workspace=Path('/native/UIF-1'))
        self.assertEqual(await self.combined.read_author_original(request),'actual-v1-original')
        self.previous.read_author_original.assert_awaited_once_with(request)
        self.dynamic.read_author_original.assert_not_awaited()
        admission=NS(workspace=request.workspace)
        self.assertEqual(self.combined.read_candidate('hint',admission),'v1-candidate')
        self.previous.read_candidate.assert_called_once_with('hint',admission)
    async def test_v2_original_never_uses_previous_route_and_unknown_selector_is_held(self):
        request=NS(workspace=Path('/native/UIF-1'))
        self.record['uif1359_ordinary_author_original']['intent']['route_id']='v2-route'
        self.assertEqual(await self.combined.read_author_original(request),'actual-v2-original')
        self.previous.read_author_original.assert_not_awaited()
        self.record['uif1359_ordinary_author_original']['intent']['model']='other-model'
        with self.assertRaises(Exception):await self.combined.read_author_original(request)
        self.previous.read_author_original.assert_not_awaited()
    async def test_review_uses_previous_proof_reader_only_for_no_v2_match_and_denials_propagate(self):
        self.assertEqual(await self.combined.read_author('stage','review'),'actual-v1-port')
        self.previous.read_author.assert_awaited_once_with('stage','review')
        self.previous.read_author.reset_mock()
        self.dynamic.read_author.side_effect=Hold('actual-denial')
        with self.assertRaisesRegex(Hold,'actual-denial'):
            await self.combined.read_author('stage','review')
        self.previous.read_author.assert_not_awaited()

    async def test_future_dynamic_route_is_selected_from_current_retained_registry(self):
        self.dynamic.models.routes += (NS(route_id='future-class-route',client='codex',model='future-model'),)
        self.record['uif1359_ordinary_author_original']['intent']={
            'route_id':'future-class-route','client':'codex','model':'future-model'}
        request=NS(workspace=Path('/native/UIF-1'))
        self.assertEqual(await self.combined.read_author_original(request),'actual-v2-original')
        self.previous.read_author_original.assert_not_awaited()


class CandidateRetainedOwnerTests(RetainedPreviousOwnerTests):
    async def test_candidate_preparation_is_forwarded_only_to_exact_retained_owner(self):
        from unittest.mock import AsyncMock
        self.previous.prepare_candidate=AsyncMock(return_value='v1-sealed-candidate')
        self.dynamic.prepare_candidate=AsyncMock(return_value='dynamic-sealed-candidate')
        admission=NS(workspace=Path('/native/UIF-1'))
        self.assertEqual(await self.combined.prepare_candidate('owner','issue','attempt',admission),'v1-sealed-candidate')
        self.dynamic.prepare_candidate.assert_not_awaited()
        self.record['uif1359_ordinary_author_original']['intent']['route_id']='v2-route'
        self.assertEqual(await self.combined.prepare_candidate('owner','issue','attempt',admission),'dynamic-sealed-candidate')
        self.assertEqual(self.previous.prepare_candidate.await_count,1)
        self.assertEqual(self.dynamic.prepare_candidate.await_count,1)
