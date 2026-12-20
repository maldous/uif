"""Pinned native candidate scheduler, actual authority, synthetic work only."""
import asyncio
import json
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
import shutil
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import test_detached_normal_launch_worker as native
import test_native_dynamic_project_worker_wire as wire_fixture
import test_native_remote_authority as repo_fixture
from uif.effect_authority import Completion
from uif.stokowski_cloudflare import launcher
from uif.stokowski_cloudflare.native_composition import NativeComposition, workspace_recovery_digest
from uif.stokowski_cloudflare.remote_authority import RemoteAuthority
from uif.stokowski_cloudflare.stock_codex import StockCodexBinding, _StockRPC


class DynamicSchedulerAcceptance(unittest.IsolatedAsyncioTestCase):
    async def test_pinned_native_poll_routes_projects_and_refills_only_released_slot(self):
        # Reuse the actual native fixture's source pins and the Worker wire
        # fixture's local authenticated transport shim and scripted stock RPC replies.
        pinned = native.NormalLaunchAcceptance()
        # Both helpers are IsolatedAsyncioTestCase objects and have not been
        # run as top-level cases. Register their cleanup on this active runner
        # so no global patch or child process can leak into the next case.
        pinned.addCleanup, pinned.enterContext = self.addCleanup, self.enterContext
        pinned.setUp()
        bridge = wire_fixture.DynamicProjectWorkerWireTest()
        bridge.addCleanup, bridge.enterContext = self.addCleanup, self.enterContext
        bridge.setUp()

        old_remote = bridge.remote
        remote = RemoteAuthority(old_remote.transport, native=old_remote.identity, quota_issuer=None,
            route=None, repository_id=old_remote.repository_id, workspace_id=old_remote.workspace_id,
            project_id=old_remote.project_id, clock=old_remote.clock)
        stock = StockCodexBinding.__new__(StockCodexBinding)
        with patch.object(StockCodexBinding, 'ready', return_value=object()):
            composition = NativeComposition(remote, '/unused', managed_codex=stock)
            projects = ('UIF', 'OffMenu')
            assignments, admissions, owners, queues, repository_paths = {}, {}, {}, {}, {}
            # Real startup parses this loaded workflow and puts even the
            # provisioned but disabled owner in the same shared pool.
            workflow = pinned.case.path.parent / 'multi-project.yaml'
            fixture_roots = {project: repo_fixture.RealCheckoutTest() for project in projects}
            for fixture in fixture_roots.values():
                self.addCleanup(fixture.doCleanups)
                fixture.setUp()
            (workflow.parent / "prompt.txt").write_text("Read only fixture.\n")
            workflow.write_text(json.dumps({
                'agent': {'max_concurrent_agents': 2},
                'projects': [{'name': project, 'max_concurrent': 1,
                              'paused': project not in projects,
                              'tracker': {'project_slug': project.lower(), 'api_key': 'fixture-only'},
                              'workspace': {'root': str(fixture_roots.get(project, pinned.case).path.parent)},
                              'states': {'investigate': {'runner': 'codex',
                                  'permission_mode': 'plan', 'session': 'fresh', 'prompt': 'prompt.txt',
                                  'transitions': {'complete': 'done'}},
                                  'done': {'type': 'terminal', 'linear_state': 'terminal'}}}
                             for project in projects + ('FutureProject',)]}), encoding='utf-8')
            scheduler = pinned.orchestrator.MultiOrchestrator(workflow)
            self.assertEqual(launcher.native_project_configuration(scheduler, projects + ('Unconfigured',)),
                             {'workflow': 'loaded', 'projects': {
                                 'FutureProject': 'paused', 'OffMenu': 'configured',
                                 'UIF': 'configured', 'Unconfigured': 'workflow_unconfigured'}})
            start = pinned.orchestrator.MultiOrchestrator.start
            activated = asyncio.Event()
            async def observe_start(owner):
                if len(scheduler.orchestrators) == 3:
                    activated.set()
                await scheduler._stop_event.wait()
            with patch.object(pinned.orchestrator.Orchestrator, 'start', observe_start):
                task = asyncio.create_task(start(scheduler))
                try:
                    await asyncio.wait_for(activated.wait(), timeout=5)
                finally:
                    scheduler._stop_event.set()
                    await task
                    await scheduler.stop()
            self.assertEqual(scheduler.pool.global_cap, 2)
            self.assertEqual(scheduler.pool.per_project_caps, dict.fromkeys(projects + ('FutureProject',), 1))
            self.assertTrue(scheduler.pool.is_paused('FutureProject'))
            self.assertFalse(scheduler.pool.try_claim('FutureProject'))
            self.assertEqual(scheduler.pool.total_running(), 0)
            self.assertEqual(bridge.exchange('@inspect'), {'out': [], 'effects': 0})
            work = {}
            winners = []
            results = {}
            uif_pid = '00000000-0000-4000-8000-000000000091'
            workspace_id = bridge.grant.scope.key.workspace_id
            reply = bridge.exchange('@enroll-fixture', {
                'request_id': 'native-scheduler-enroll', 'expected_coordinator_epoch': 2,
                'binding': {'project': 'UIF', 'workspace_id': workspace_id, 'project_id': uif_pid,
                            'repository_id': 'uif-fixture-repo', 'repository': 'maldous/uif'},
                'evidence_sha256': 'a' * 64,
            })
            self.assertEqual(reply['binding']['project'], 'UIF')
            for project in projects:
                repo = fixture_roots[project]
                repository_paths[project] = {}
                if project == 'UIF':
                    repo.git('remote', 'set-url', 'origin', 'https://github.com/maldous/uif.git')
                root = repo.path.parent
                owner = scheduler.orchestrators[project]
                pool_state = owner.pool
                owner.workflow = SimpleNamespace(config=pinned.config.ServiceConfig(
                    workspace=pinned.config.WorkspaceConfig(root=str(root)),
                    tracker=pinned.config.TrackerConfig(project_slug=project.lower()),
                    states={'investigate': pinned.config.StateConfig(name='investigate', runner='codex',
                            permission_mode='plan', session='fresh')}))
                async def candidates(slug, stages, *, name=project):
                    self.assertEqual(slug, name.lower())
                    return list(queues[name])
                owner._load_workflow = lambda: []
                owner._reconcile = AsyncMock()
                owner._handle_gate_responses = AsyncMock()
                owner._evict_terminal_gates = AsyncMock()
                owner._refresh_management_holds = AsyncMock()
                owner._ensure_linear_client = lambda c=SimpleNamespace(fetch_candidate_issues=candidates,
                    fetch_issue_snapshots=AsyncMock(return_value={})): c
                owners[project] = owner
                queues[project] = []
                for n in (1, 2):
                    path = root / (project.upper() + '-' + str(n + 10))
                    shutil.copytree(repo.path, path)
                    identifier = '00000000-0000-4000-8000-' + str(
                        (100 if project == 'UIF' else 200) + n).zfill(12)
                    issue = pinned.issue.__class__(identifier, path.name, 'Fixture ' + str(n),
                            'Bounded read-only fixture', state='In Progress', priority=n)
                    owner._issue_current_state[issue.id] = 'investigate'
                    owner._issue_state_runs[issue.id] = 1
                    owner._announced_states.add((issue.id, 'investigate', 1))
                    queues[project].append(issue)
                    source = replace(repo.grant.source,
                                     repository='maldous/uif' if project == 'UIF' else 'maldous/offmenu')
                    scope = remote.project_scope(project, issue.id, source)
                    attempt = 'fixture-' + path.name
                    grant = replace(bridge.grant, scope=scope, source=source, attempts=(attempt,),
                                    scope_sha256=pinned.publication.scope(issue))
                    work[issue.id] = (issue, grant)
                    repository_paths[project][issue.id] = path
                    response = bridge.exchange('@grant-fixture', {
                        'request_id': 'grant-' + attempt, 'previous_sha256': None, 'grant': {
                            'scope': asdict(scope), 'source': asdict(source),
                            'sessions': [remote.identity.session_id], 'attempt_ids': [attempt],
                            'reconstruction_sha256': grant.reconstruction_sha256,
                            'valid_until': int(wire_fixture.same_worker.NOW.timestamp()) + 300,
                            'allow_comments': False, 'allow_uploads': False,
                            'allow_provider': True, 'review_of': {},
                        },
                    })
                    self.assertIn('grant_sha256', response)
                    info = path.stat()
                    assignments[issue.id] = {'project': project, 'workspace_root': str(root),
                        'workspace_binding': {'path': str(path), 'device': info.st_dev, 'inode': info.st_ino,
                            'original_claim_id': grant.claim(remote.identity).request_id},
                        'git_config_sha256': sha256((path / '.git/config').read_bytes()).hexdigest(),
                        'prepared_tree_sha256': workspace_recovery_digest(path),
                        'source': asdict(source), 'scope_sha256': grant.scope_sha256,
                        'reconstruction_sha256': grant.reconstruction_sha256, 'attempts': [attempt]}
                    admissions[issue.id] = {'investigate': {'project': project, 'scope_sha256': grant.scope_sha256,
                        'attempt': attempt, 'write_roots': [], 'read_paths': ['guide.md']}}
            composition.installation = lambda: {'assignments': assignments, 'coordinator_epoch': 2,
                'workspace_root': str(owners['OffMenu'].cfg.workspace.resolved_root())}

            async def worker_observation(owner, issue, attempt):
                active = composition.current(issue.id)
                self.assertEqual(active.project, owner.project_name)
                self.assertEqual(active.lease.fence.scope, work[issue.id][1].scope)
                self.assertEqual(active.lease.fence.source, work[issue.id][1].source)
                winners.append((owner.project_name, issue.id, active))
                thread = issue.id
                turn = active.attempt_id
                self.assertEqual(turn, work[issue.id][1].attempts[0])
                attempt.session_id = turn
                final = {'type': 'agentMessage', 'id': 'final', 'phase': 'final_answer',
                         'text': 'Completed ' + turn}
                frames = [
                    {'id': 1, 'result': {'turn': {'id': turn}}},
                    {'method': 'item/completed', 'params': {'threadId': thread, 'turnId': turn,
                                                          'item': final}},
                    {'method': 'turn/completed', 'params': {'threadId': thread,
                        'turn': {'id': turn, 'status': 'completed', 'itemsView': 'notLoaded', 'items': []}}},
                ]
                socket = SimpleNamespace(send=AsyncMock(), recv=AsyncMock(side_effect=list(map(json.dumps, frames))))
                result, exhausted = await _StockRPC(socket, 'plus').turn(
                    thread, 'fixture-model', issue.title, on_started=lambda: None)
                self.assertEqual(json.loads(socket.send.await_args.args[0])['params']['threadId'], thread)
                self.assertFalse(exhausted)
                self.assertEqual(result, final['text'])
                attempt.result_text = result
                attempt.status = 'succeeded'
                results[issue.id] = sha256(result.encode()).hexdigest()

            # Always restore imported pinned modules after the test.
            for obj, names in ((pinned.orchestrator.Orchestrator, ('_dispatch', '_is_eligible', '_run_worker')),
                               (pinned.orchestrator.MultiOrchestrator, ('start',)),
                               (pinned.orchestrator, ('run_turn',)), (pinned.runner, ('run_turn',))):
                for name in names:
                    self.enterContext(patch.object(obj, name, getattr(obj, name)))
            self.enterContext(patch.object(pinned.orchestrator.Orchestrator, '_run_worker', worker_observation))
            config = {'provider_mode': 'codex', 'projects': list(projects), 'admissions': admissions,
                'accounts': dict(zip(('OffMenu', 'UIF', 'ANQR', 'CIX', 'CQ'), (x * 32 for x in 'abcde')))}
            with patch.object(launcher, '_protected_json', return_value=config):
                launcher.configure(pinned.runner, pinned.orchestrator, pinned.publication,
                    policy=Path('/unused'), database=pinned.case.path.parent / 'scheduler-budget.sqlite',
                    authority_lifecycle=composition)

                # Candidate from wrong tracker never borrows an admitted assignment.
                wrong = queues['OffMenu'][0]
                queues['UIF'].append(wrong)
                owners['UIF']._issue_current_state[wrong.id] = 'investigate'
                owners['UIF']._issue_state_runs[wrong.id] = 1
                self.assertFalse(owners['UIF']._is_eligible(wrong))

                # Both distinct project offers are eligible on the same poll snapshot.
                for project in projects:
                    self.assertTrue(owners[project]._is_eligible(queues[project][0]))

                # Pausing only one project leaves its peer eligible.
                pool_state.pause('UIF')
                await owners['UIF']._tick()
                await owners['OffMenu']._tick()
                await asyncio.gather(*owners['OffMenu']._tasks.values())
                self.assertEqual([entry[0] for entry in winners], ['OffMenu'])
                self.assertEqual(pool_state.project_running('OffMenu'), 1)
                pool_state.resume('UIF')
                await owners['UIF']._tick()
                await asyncio.gather(*owners['UIF']._tasks.values())
                self.assertEqual([entry[0] for entry in winners], ['OffMenu', 'UIF'])
                self.assertEqual(pool_state.total_running(), 2)
                # A repeated poll with both slots occupied changes no authority state.
                for owner in owners.values():
                    await owner._tick()
                self.assertEqual(len(winners), 2)
                self.assertEqual(sum(path == '/v1/claim' for path, _, _ in bridge.worker.calls), 2)

                # Complete each fixture original via exact Control attestation,
                # then let the next real candidate poll refill that slot only.
                for project, done, original in winners[:]:
                    issue, grant = work[done]
                    workspace = repository_paths[project][done]
                    key = grant.claim(remote.identity).request_id
                    receipts = workspace / '.git/uif-original-effects'
                    composition.record_settled(grant, original, workspace)
                    self.assertTrue((receipts / (key + '.settled')).is_file())
                    self.assertFalse((receipts / (key + '.released')).exists())
                    await owners[project]._tick()
                    self.assertEqual(pool_state.project_running(project), 1)
                    self.assertEqual(sum(p == project for p, _, _ in winners), 1)
                    completion = Completion(original.lease.fence, True, results[done])
                    bridge.exchange('@attest-completion', {'request_id': 'scheduler-complete-' + project,
                        'fact': {'kind': 'completion', 'completion': asdict(completion)}})
                    self.assertIsNotNone(composition.try_release(grant, workspace))
                    self.assertTrue((receipts / (key + '.released')).is_file())
                    owner = owners[project]
                    owner._finish_worker_bookkeeping(issue, owner.running[done])
                    queues[project] = [issue for issue in queues[project] if issue.id != done]
                    await owner._tick()
                    await asyncio.gather(*owner._tasks.values())
                self.assertEqual([entry[0] for entry in winners], ['OffMenu', 'UIF', 'OffMenu', 'UIF'])
                self.assertEqual(len({entry[1] for entry in winners}), 4)
                self.assertEqual(sum(path == '/v1/claim' for path, _, _ in bridge.worker.calls), 4)
                self.assertEqual(bridge.exchange('@inspect'), {'out': [], 'effects': 0})
