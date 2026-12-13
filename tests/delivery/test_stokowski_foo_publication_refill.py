"""Offline publication release joined to pinned Core intake and worker start.

The existing restart scenario supplies the real publication journal and release
reconciliation. Tracker, source-owner and worker execution are synthetic ports;
Core eligibility, slot admission, dispatch and task creation remain real.
"""
import asyncio
import json
from contextlib import nullcontext
from dataclasses import asdict
from hashlib import sha256
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock, patch

import test_stokowski_foo_publish_restart as restart
from uif.effect_authority import SourcePin
from uif.stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinarySource
from uif.stokowski_foo_refill import RefillSourceReceipt, bind_foo_refill, bind_publication_release_observer
from uif import stokowski_foo_publication_settlement as settlement


class PublicationRefill(unittest.IsolatedAsyncioTestCase):
    async def test_reconciled_publication_starts_distinct_issue_without_linear_done(self):
        selected = os.environ.get('UIF_FULL_NATIVE_CORE')
        if not selected:
            self.skipTest('parent must supply pinned UIF_FULL_NATIVE_CORE')
        core = Path(selected).resolve()
        expected = os.environ.get('UIF_FULL_NATIVE_CORE_SHA256',
            '59b063610dea19c18b736d3949607712f4c3ad0d8187c9956e5d6019b29d0352')
        self.assertEqual(sha256((core/'stokowski/orchestrator.py').read_bytes()).hexdigest(), expected)
        sys.path.insert(0, str(core))
        self.addCleanup(lambda: sys.path.remove(str(core)))
        from stokowski import config, models, orchestrator, publication
        from stokowski.pool import ConcurrencyPool
        self.assertEqual(Path(orchestrator.__file__).resolve().parent, core/'stokowski')

        # Reuse the complete lost-install/probe/deployment/release scenario rather
        # than duplicate its protected originals or manufacture a completion.
        fixture = restart.Restart('test_lost_install_reply_to_independent_probe_and_publication_release')
        fixture.addCleanup = self.addCleanup
        fixture.setUp()
        captured = {}
        original_install = settlement.install_foo_publication_settlement
        def retain(*args, **kwargs):
            captured.update(kwargs)
            return original_install(*args, **kwargs)
        with patch.object(settlement, 'install_foo_publication_settlement', side_effect=retain):
            await fixture.test_lost_install_reply_to_independent_probe_and_publication_release()
        journal = captured['journal']
        remote = captured['composition'].remote
        pin = captured['notify_release'].await_args.args[2]
        capture, proof = journal.read_original(pin)
        b = proof.candidate.binding
        first = models.Issue(b.issue_id, b.issue, 'Published issue', 'Published issue', state='In Progress')
        second = models.Issue('00000000-0000-4000-8000-000000000843', 'UIF-843',
                              'Independent next issue', 'Independent next issue', state='Todo')
        self.assertNotEqual(first.id, second.id)
        # The original scope is intentionally retained: only the authenticated
        # publication journal may suppress this still-open tracker issue.
        real_scope = publication.scope
        self.enterContext(patch.object(publication, 'scope',
            side_effect=lambda issue: b.scope_sha256 if issue.id == first.id else real_scope(issue)))
        pool = ConcurrencyPool(global_cap=1, per_project_caps={'UIF':1})
        owner = orchestrator.Orchestrator(fixture.f.path/'workflow.yaml', 'UIF', pool=pool)
        state = config.StateConfig(name='investigate', prompt='prompt.md', runner='codex', session='fresh',
                                   permission_mode='auto', transitions={'complete':'done'})
        service = config.ServiceConfig(workspace=config.WorkspaceConfig(root=str(fixture.f.path)),
            tracker=config.TrackerConfig(project_slug='fixture'), states={'investigate':state,
                'done':config.StateConfig(name='done', type='terminal')},
            delivery={'repo':'maldous/uif','base':'develop','origin':'https://github.com/maldous/uif.git'})
        (fixture.f.path/'prompt.md').write_text('Qualify synthetic work.')
        owner.workflow_path.write_text(json.dumps({'projects':[{'name':'UIF',
            'tracker':{'project_slug':'fixture','api_key':'fixture-only'},
            'workspace':{'root':str(fixture.f.path)},
            'delivery':{'repo':'maldous/uif','base':'develop','origin':'https://github.com/maldous/uif.git'},
            'states':{name:asdict(stage) for name,stage in service.states.items()}}],
            'agent':{'max_concurrent_agents':1}}))
        owner.workflow = config.WorkflowDefinition(service, '{{ issue.title }}')
        issues = {issue.id:issue for issue in (first, second)}
        class Tracker:
            async def fetch_candidate_issues(self, *args, **kwargs): return [first, second]
            async def fetch_issue(self, key, *args): return issues[key]
            async def fetch_comments(self, *args): return []
            async def fetch_issues_by_states(self, *args, **kwargs): return []
            async def fetch_issue_states_by_ids(self, ids): return {key:issues[key].state for key in ids}
            async def fetch_issue_snapshots(self, ids, *args): return {key:(issues[key], []) for key in ids}
            async def update_issue_state(self, *args): raise AssertionError('no Linear transition required')
        owner._linear = Tracker()
        for name in ('_is_eligible', '_resume_settlement', '_run_worker'):
            self.enterContext(patch.object(orchestrator.Orchestrator, name,
                                          getattr(orchestrator.Orchestrator, name)))
        settlement.install_foo_publication_only_mode(orchestrator.Orchestrator, publication,
            settlement.FooPublicationOnlyPorts(captured['composition'], journal,
                captured['observe_completion'], captured['attest_completion'], captured['notify_release'],
                release_transition=lambda: nullcontext(lambda: None), reserve_release=AsyncMock()))
        self.assertFalse(owner._is_eligible(first))
        self.assertNotIn(first.id, owner.claimed)
        self.assertNotIn(first.id, owner.running)
        self.assertEqual(pool.project_running('UIF'), 0)

        # The current develop can advance again after the first verified merge.
        source = SourcePin(b.repo, 'develop', '8'*40, '8'*40, '7'*40)
        self.assertNotEqual(source.head, proof.assignment.source.head)
        retained = {}
        selected_source = None
        refreshes = []
        async def refresh(witness):
            nonlocal selected_source
            self.assertEqual(witness.verified_merge, capture['deployment']['source_commit'])
            refreshes.append(witness)
            selected_source = CurrentOrdinarySource(source, source.base, fixture.f.path/'source.bundle', '4'*64)
            retained[witness.operation] = RefillSourceReceipt(witness.operation, source, witness.release_sha256)
        started = asyncio.Event()
        finish = asyncio.Event()
        starts = []
        async def worker(issue, *args, **kwargs):
            # Entered by Core's actual dispatch task, never called by this test.
            self.assertIn(issue.id, owner.running)
            self.assertIn(issue.id, owner.claimed)
            self.assertEqual(selected_source.source, source)
            starts.append((issue.id, selected_source.source.head))
            started.set()
            await finish.wait()
        self.enterContext(patch.object(owner, '_run_worker', side_effect=worker))
        scans = []
        def request_refill():
            scans.append(asyncio.create_task(owner._tick()))
            return True
        receive = bind_foo_refill(project='UIF', repository=b.repo,
            observe_released=bind_publication_release_observer(remote=remote, repository=b.repo,
                read_retained=AsyncMock(side_effect=journal.read_original)),
            observe_refresh=AsyncMock(side_effect=retained.get), refresh_source=refresh,
            select_standing_source=AsyncMock(side_effect=lambda project:selected_source),
            can_refill=lambda:not pool.is_paused('UIF'), request_refill=request_refill)
        try:
            self.assertTrue(await receive(pin))
            await asyncio.wait_for(asyncio.gather(*scans), 3)
            await asyncio.wait_for(started.wait(), 3)
            self.assertEqual(starts, [(second.id, source.head)])
            self.assertIn(second.id, owner._tasks)
            self.assertEqual(pool.project_running('UIF'), 1)
            self.assertEqual(first.state, 'In Progress')
            self.assertTrue(journal.completed('UIF', first.id, b.scope_sha256))
            self.assertFalse(await receive(pin))
            self.assertEqual(len(refreshes), 1)
            self.assertEqual(len(scans), 1)
        finally:
            finish.set()
            tasks = list(owner._tasks.values()) + scans
            for task in tasks:
                if not task.done(): task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


if __name__ == '__main__':
    unittest.main()
