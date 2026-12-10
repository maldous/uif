"""Actual Core binding and enrolled permission → normal Stock reservation.

No model/network; external claim/Root placement are explicit typed fixtures.
"""
import asyncio,json,runpy
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock,Mock,patch
import test_stokowski_scoped_author_permission as fixture
from uif.stokowski_foo_author_runtime import FooAuthorRuntimePorts
from uif.stokowski_scoped_author_permission import install_scoped_author_permission
from uif.stokowski_native_provider_runner import NATIVE_STAGE_POLICIES

class ScopedAuthorPromptTests(IsolatedAsyncioTestCase):
 def setUp(self):
  self.fx=fixture.ScopedPermissionTests();self.fx.setUp()
  for callback,args,kwargs in self.fx._cleanups:self.addCleanup(callback,*args,**kwargs)
  self.fx._cleanups.clear()
  self.adapter=self.fx.root_source
  self.fx.issue.title='Preserve exact supplied task'
  self.fx.issue.description='Change only src/approved.py; verify local checks. Do not publish.'
  from stokowski import publication
  self.fx.issue.scope=publication.scope(self.fx.issue)
  self.fx.assignment=replace(self.fx.assignment,scope_sha256=self.fx.issue.scope)
  self.fx.admission=replace(self.fx.admission,assignment=self.fx.assignment)
  self.fx.composition.resolve_writable_author_admission.return_value=self.fx.admission
 async def install_and_run(self):
  import stokowski.orchestrator as actual
  from stokowski.prompt import render_template
  fx=self.fx;fx.native._tasks[fx.issue.id]=asyncio.current_task()
  fx.native.cfg.tracker=NS(project_slug='fixture')
  fx.native.cfg.claude=fx.config
  fx.native._native_stage_custody_contract=lambda issue,state:actual.Orchestrator._native_stage_custody_contract(fx.native,issue,state)
  binding=actual.Orchestrator._native_stage_binding(fx.native,fx.issue,'investigate',fx.attempt)
  stage=Path('/opt/uif-stokowski/uif1313-normal-local-authority-7d054c2/workflow/prompts/shared-investigate.md')
  global_prompt=stage.with_name('shared-global.md')
  if not stage.exists():self.skipTest('Actual selected Foo Core prompt qualification')
  self.original_prompt=binding+render_template(global_prompt.read_text(),{'issue_description':fx.issue.description})+'\n'+stage.read_text()
  original=fx.core.run_turn
  async def capture(runner,cfg,hooks,prompt,*args,**kwargs):
   self.sent=prompt;return await original(runner,cfg,hooks,prompt,*args,**kwargs)
  fx.core.run_turn=capture
  def permission(orchestration,publication,prepared):
   return install_scoped_author_permission(orchestration,publication,composition=fx.composition,
      stage_policies=dict(NATIVE_STAGE_POLICIES),managed_projects=frozenset({'UIF'}))
  ports=FooAuthorRuntimePorts(Mock(),Mock(),AsyncMock(),Mock(),Mock(),install_permission=permission)
  installed=self.adapter['bind_scoped_source_ports'](ports)
  self.assertTrue(installed.install_permission(fx.core,fx.publication,None))
  installed_run=fx.core.run_turn
  async def input_prompt(runner,cfg,hooks,prompt,*args,**kwargs):
   return await installed_run(runner,cfg,hooks,self.original_prompt,*args,**kwargs)
  fx.core.run_turn=input_prompt
  with self.assertRaises(fixture.ReachedEnrolledStockReservation):await fx.run_owned()
  return fx
 async def test_actual_core_plan_binding_gets_exact_effective_root_grant_and_task(self):
  fx=await self.install_and_run()
  self.assertIn('"permission_mode": "plan"',self.sent)
  self.assertIn('"effective_permission_mode": "auto"',self.sent)
  payload=json.loads(self.sent.split('## Effective enrolled Author input\n',1)[1].split('\n',1)[0])
  self.assertEqual(payload['approved_relative_paths'],list(fx.admission.approved_paths))
  self.assertEqual(payload['workspace_directory'],list(fx.admission.workspace_directory))
  self.assertEqual(payload['prepared_commit'],fx.assignment.source.head)
  self.assertEqual(payload['placement_sha256'],fx.admission.placement_sha256)
  task=json.loads(self.sent.split('## Exact current Linear user task\n',1)[1])
  self.assertEqual(task,{'title':fx.issue.title,'description':fx.issue.description})
  self.assertEqual(fx.reservations[0][0].permission_mode,'auto')
  self.assertFalse((fx.workspace/'.stokowski/working-source.json').exists())
 async def test_unenrolled_legacy_and_other_stage_prompt_remain_exact(self):
  prompt='## Current native controller stage binding\n'+json.dumps({'project':'UIF','stage':'investigate','run':1,'scope_sha256':'a'*64})+'\n'
  result=self.adapter['_scoped_prompt'](prompt,'codex',replace(self.fx.config,permission_mode='auto'),
      self.fx.workspace,self.fx.issue,self.fx.attempt)
  self.assertEqual(result,prompt)
  self.assertEqual(self.adapter['_scoped_prompt']('original','claude',self.fx.config,
      self.fx.workspace,self.fx.issue,self.fx.attempt),'original')
 async def test_placement_change_is_refused_before_stock_reservation(self):
  self.fx.admission=replace(self.fx.admission,workspace_directory=(0,0))
  self.fx.composition.resolve_writable_author_admission.return_value=self.fx.admission
  with self.assertRaisesRegex(fixture.Unavailable,'prepared directory changed'):await self.install_and_run()
 async def test_declined_installer_restores_original_input_boundary(self):
  original=self.fx.core.run_turn
  ports=FooAuthorRuntimePorts(Mock(),Mock(),AsyncMock(),Mock(),Mock(),install_permission=lambda *args:False)
  self.assertFalse(self.adapter['bind_scoped_source_ports'](ports).install_permission(self.fx.core,self.fx.publication,None))
  self.assertIs(self.fx.core.run_turn,original)
