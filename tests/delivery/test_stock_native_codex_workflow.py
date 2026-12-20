"""Exercise Foo's retained native package without installing a runner overlay."""
import asyncio
from dataclasses import replace
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch


ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / 'config/stokowski-native-codex.yaml'
CORE = Path('/opt/uif-stokowski/native-core-20261113-a1/python/stokowski')


class StockNativeWorkflowTests(unittest.IsolatedAsyncioTestCase):
    async def test_local_completion_releases_original_and_next_poll_refills(self):
        try:
            from stokowski import models, orchestrator, publication, runner
        except ImportError:
            self.skipTest('requires retained Foo native package')
        if Path(orchestrator.__file__).resolve().parent != CORE:
            self.skipTest('requires retained Foo native package')

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = json.loads(WORKFLOW.read_text())
            names = [p['name'] for p in config['projects']]
            self.assertEqual(names, ['OffMenu', 'UIF'])
            self.assertEqual(config['agent']['max_concurrent_agents'], 64)
            for project in config['projects']:
                project['tracker']['api_key'] = 'fixture'
                project['workspace']['root'] = str(root / project['name'])
                project['max_concurrent'] = 1
            workflow = root / 'workflow.yaml'
            workflow.write_text(json.dumps(config))
            multi = orchestrator.MultiOrchestrator(workflow)
            projects, errors = multi._initial_load()
            self.assertEqual(errors, [])
            multi._refresh_pool_caps()
            for project in projects:
                owner = orchestrator.Orchestrator(workflow, project.name, pool=multi.pool)
                self.assertEqual(owner._load_workflow(), [])
                self.assertEqual(owner.project.delivery['repo'], 'maldous/' + project.name.lower())
                issues = [models.Issue(f'{project.name}-{n}', f'{project.name}-{n}', 'fixture',
                                       state='In Progress', priority=n) for n in (1, 2, 3)]
                for issue in issues:
                    owner._issue_current_state[issue.id] = 'publish'
                    owner._issue_state_runs[issue.id] = 1
                    path = owner._settlement_path(issue)
                    path.mkdir(parents=True)
                    publication.save(path, publication.RECORD, {'acceptance_kind': 'fixture'})
                tracker = AsyncMock()
                tracker.fetch_candidate_issues.side_effect = lambda *_: list(issues)
                tracker.fetch_issue_snapshots.return_value = {}
                tracker.fetch_issue.side_effect = lambda key, *_: next(i for i in issues if i.id == key)
                def update(key, state):
                    index = next(n for n, item in enumerate(issues) if item.id == key)
                    issues[index] = replace(issues[index], state=state)
                    return True
                tracker.update_issue_state.side_effect = update
                owner._ensure_linear_client = lambda: tracker
                owner._handle_gate_responses = AsyncMock()
                owner._reconcile = AsyncMock()
                owner._evict_terminal_gates = AsyncMock()
                owner._refresh_management_holds = AsyncMock()
                started = []
                finish = asyncio.Event()

                async def fixture_worker(issue, attempt):
                    started.append(issue.id)
                    self.assertEqual(owner._states_for(issue)[attempt.state_name].runner, 'codex')
                    argv = runner.build_codex_args(owner.cfg.claude.model, 'fixture', owner._settlement_path(issue))
                    self.assertIn('exec', argv)
                    await finish.wait()
                    # Model output and independent publisher readback are fixture inputs.
                    if issue.id != issues[2].id:
                        owner._publication_receipts[issue.id] = 'fixture-publisher-readback'
                    attempt.status = 'succeeded'
                    attempt.publication_event = 'complete'
                    await owner._on_worker_exit(issue, attempt)

                with patch.object(owner, '_run_worker', fixture_worker):
                    await owner._tick()
                    await asyncio.sleep(0)
                    first = issues[0].id
                    self.assertEqual(started, [first])
                    self.assertIn(first, owner.claimed)
                    await owner._tick()
                    self.assertEqual(started, [first])
                    finish.set()
                    await asyncio.gather(*owner._tasks.values())
                    self.assertIn(first, owner.completed)
                    self.assertNotIn(first, owner.claimed)
                    self.assertEqual(multi.pool.project_running(project.name), 0)
                    await owner._tick()
                    await asyncio.gather(*owner._tasks.values())
                    self.assertEqual(started, [i.id for i in issues[:2]])
                    self.assertEqual([i.state for i in issues[:2]], ['Done', 'Done'])
                    await owner._tick()
                    await asyncio.gather(*owner._tasks.values())
                    held = issues[2]
                    self.assertIn(held.id, owner.claimed)
                    pending = owner.running[held.id]
                    self.assertEqual(pending.status, 'settling')
                    self.assertTrue((owner._settlement_path(held) / '.stokowski/settlement.json').is_file())
                    self.assertFalse(await owner._resume_settlement(held, pending))
                    await owner._tick()
                    self.assertEqual(started.count(held.id), 1)
                    self.assertEqual(held.state, 'In Progress')
                    self.assertEqual(tracker.update_issue_state.await_count, 2)

    async def test_cold_report_unknown_restores_original_without_model_replay(self):
        try:
            from stokowski import models, orchestrator, publication
        except ImportError:
            self.skipTest('requires retained Foo native package')
        if Path(orchestrator.__file__).resolve().parent != CORE:
            self.skipTest('requires retained Foo native package')
        rows = {'UIF': ('UIF-1327', 'b13b715f-8fb0-4282-86c5-7cfe25ad0c84'),
                'OffMenu': ('UIF-1337', 'ed5d0d33-cd2f-4424-95af-32afaddad1b2')}
        with tempfile.TemporaryDirectory() as directory:
            cfg = json.loads(WORKFLOW.read_text())
            for project in cfg['projects']:
                project['tracker']['api_key'] = 'fixture'
                project['workspace']['root'] = str(Path(directory) / project['name'])
            workflow = Path(directory) / 'workflow.yaml'
            workflow.write_text(json.dumps(cfg))
            for project, (identifier, uuid) in rows.items():
                owner = orchestrator.Orchestrator(workflow, project)
                self.assertEqual(owner._load_workflow(), [])
                issue = models.Issue(uuid, identifier, 'fixture', state='Todo')
                path = owner._settlement_path(issue)
                path.mkdir(parents=True)
                record = dict(issue_id=uuid, state='investigate', run=1, kind='worker',
                              phase='report-unknown', original_status='succeeded', report_posted=False,
                              event='report-blocked', target='delivery-exception', session_id='fixture-attempt')
                publication.save(path, Path('.stokowski/settlement.json'), record)
                owner._publication_comments = AsyncMock(return_value=[])
                owner._run_worker = AsyncMock(side_effect=AssertionError('worker replay'))
                await owner._resolve_current_state(issue, comments=[])
                self.assertFalse(await owner._tasks[uuid])
                owner._publication_comments.assert_not_awaited()
                self.assertIn(uuid, owner.claimed)
                self.assertFalse(owner._is_eligible(issue))
                self.assertEqual(owner.running[uuid].session_id, 'fixture-attempt')
                owner._dispatch(issue)
                owner._run_worker.assert_not_called()
