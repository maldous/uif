"""Dated selected-workflow coverage, not a live runtime qualification."""
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from uif.native_model_adapter import Unavailable
from uif.stokowski_native_provider_runner import (NATIVE_STAGE_POLICIES,NativeStagePolicy,
    validate_native_stage_policies)

EVIDENCE=Path(__file__).parent/'fixtures/uif_selected_stage_policy_20261211.json'

class SelectedNativeStageCoverage(unittest.TestCase):
    def setUp(self):self.evidence=json.loads(EVIDENCE.read_text())
    def parsed(self,states):return {name:SimpleNamespace(**{'name':name,**value}) for name,value in states.items()}
    def test_both_selected_workflows_cover_all_agent_roles_without_model_name_assumptions(self):
        expected=self.evidence['role_policies']
        for name,edition in self.evidence['workflows'].items():
            with self.subTest(workflow=name):
                policies=validate_native_stage_policies(self.parsed(edition['states']))
                self.assertEqual({name:p.role for name,p in policies.items()},expected)
                self.assertTrue(all(not p.legacy and not p.required_capabilities for p in policies.values()))
                self.assertTrue(edition['states']['assess']['admission_review'])
                self.assertEqual(edition['states']['assess']['permission_mode'],'plan')
                self.assertEqual(edition['states']['independent-review']['publication']['role'],'review')
                self.assertEqual(edition['states']['publish']['publication']['role'],'publish')
    def test_rework_uses_same_declared_role_and_gate_terminal_never_request_model(self):
        for edition in self.evidence['workflows'].values():
            states=edition['states'];policies=validate_native_stage_policies(self.parsed(states))
            self.assertEqual(states['investigate']['transitions']['report-rework'],'investigate')
            self.assertEqual(states['independent-review']['transitions']['report-rework'],'investigate')
            for name,state in states.items():
                if state['type']!='agent':
                    self.assertNotIn(name,policies)
                    if state.get('rework_to'):
                        self.assertEqual(policies[state['rework_to']].role,'assess')
            self.assertEqual(self.evidence['deterministic_roles'],['publish'])
    def test_new_agent_alias_is_held_until_explicit_owner_role_declaration(self):
        states=deepcopy(self.evidence['workflows']['default']['states'])
        states['documentation-rework']={**states['investigate'],'runner':'claude'}
        with self.assertRaisesRegex(Unavailable,'documentation-rework'):
            validate_native_stage_policies(self.parsed(states))
        policies={**NATIVE_STAGE_POLICIES,'documentation-rework':NativeStagePolicy('author')}
        self.assertEqual(validate_native_stage_policies(self.parsed(states),policies)['documentation-rework'].role,'author')
        # This is role dispatch coverage only. Receipt/claim aliases are a
        # distinct contract, explicitly tested below instead of inferred here.
    def test_deterministic_action_even_with_runner_is_excluded(self):
        states=self.parsed({'install':{'type':'action','runner':'claude'},'done':{'type':'terminal'}})
        self.assertEqual(dict(validate_native_stage_policies(states)),{})

class StockAuthorAliasBoundary(unittest.IsolatedAsyncioTestCase):
    async def test_declared_alias_does_not_forge_canonical_stock_author_receipt(self):
        import test_stokowski_native_stock_author as stock_fixture
        from uif.stokowski_native_stock_author import reserve_stock_native_author
        f=stock_fixture.StockNativeAuthorTests();self.addCleanup(f.doCleanups);await f.setup_fixture()
        self.assertIsNotNone(await reserve_stock_native_author(f.stage,f.choice,f.port))
        self.assertIsNone(await reserve_stock_native_author(replace(f.stage,stage='documentation-rework'),f.choice,f.port))
