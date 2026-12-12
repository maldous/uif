"""Dynamic selected-route bridge into the real retained candidate checkpoint."""
from pathlib import Path
from dataclasses import replace
from importlib.util import find_spec
from types import SimpleNamespace as NS
from unittest import SkipTest
from unittest.mock import AsyncMock,Mock,patch

if find_spec("stokowski") is None:
    raise SkipTest("requires retained native Stokowski Core")

import test_stokowski_normal_candidate_checkpoint as checkpoint_fixture
from stokowski import publication
from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from uif.stokowski_foo_stock_model_lineage import PrivateStockAuthorModels
from uif.stokowski_foo_stock_model_lineage import bind_stock_model_lineage

class DynamicCandidateCheckpoint(checkpoint_fixture.CandidateCheckpointTests):
 async def asyncSetUp(self):
  baseline=publication.checkpoint
  while hasattr(baseline,'_uif_normal_original'):baseline=baseline._uif_normal_original
  self.enterContext(patch.object(publication,'checkpoint',baseline))
  await super().asyncSetUp()
  self.fx._asyncioRunner=self._asyncioRunner
 def lineage(self):
  chosen=self.fx.port;foreign=replace(chosen.route,route_id='other-route',model='other-model')
  other=replace(chosen,route=foreign)
  models=PrivateStockAuthorModels(NS(),lambda route:chosen if route==chosen.route else other,(foreign,chosen.route))
  return bind_stock_model_lineage(models,publication,composition=self.composition)
 async def prepare(self):
  import asyncio
  self.owner._tasks[self.issue.id]=asyncio.current_task()
  return await self.lineage().prepare_candidate(self.owner,self.issue,self.attempt,self.admission)
 async def test_actual_second_route_checkpoint_and_cold_original_keep_same_grant(self):
  prior=self.admission.assignment;binding=await self.prepare();head=self.fx.git('rev-parse','HEAD')
  # Rebuilding the retained readers simulates discovery withdrawal/restart.
  candidate=self.lineage().read_normal_candidate(OrdinaryAdmissionCandidate('UIF',self.issue.id,publication.scope(self.issue)),self.admission)
  self.assertEqual(candidate.binding.candidate,head)
  self.assertEqual(await self.prepare(),binding)
  self.assertEqual(self.fx.git('rev-parse','HEAD'),head)
  self.assertEqual(self.admission.assignment,prior)
  self.assertEqual(candidate.author_attempt_id,prior.attempts[0])
