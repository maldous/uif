"""Offline exercise of the native candidate-to-enrolled-owner seam."""
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import test_ordinary_provisioning as provisioning_fixture
from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare import launcher
from uif.stokowski_cloudflare.native_composition import NativeComposition
from uif.stokowski_cloudflare.native_provisioned_assignments import verify_record


class NativeOrdinaryOwnerPortTest(unittest.IsolatedAsyncioTestCase):
    def setup_native(self, *, port=None):
        fixture = provisioning_fixture.OrdinaryProvisioningTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        plan = fixture.plan
        valid = SimpleNamespace(id=plan.attempt.scope.key.issue_id, identifier=plan.issue_identifier,
                                title='Read only', state='Ready', blocked_by=[], scope='e' * 64)
        held = SimpleNamespace(id='00000000-0000-0000-0000-000000000009', identifier='UIF-9',
                               title='Held original', state='Todo', blocked_by=[], scope='9' * 64)
        liar = SimpleNamespace(id='00000000-0000-0000-0000-000000000010', identifier='UIF-10',
                               title='Receipt but no publication', state='Ready', blocked_by=[], scope='8' * 64)
        gated = SimpleNamespace(id='00000000-0000-0000-0000-000000000011', identifier='UIF-11',
                                title='Management hold', state='Ready', blocked_by=[held], scope='7' * 64)

        plan_stage = SimpleNamespace(type='agent', runner='codex', permission_mode='plan',
                                     session='fresh', hooks=None, admission_review=False, publication=False)
        decisions = []
        dispatch_spy = Mock()

        class Owner:
            def __init__(self, project='UIF'):
                self.project_name = project
                self.pool = SimpleNamespace(is_paused=lambda _: self.paused)
                self.paused = False
                self._input_hold_repairs = {}
                self._issue_state_runs = {}
                self._issue_current_state = {}
                self.issues = [held, liar, gated, valid]
                self.full = False

            async def _tick(self):
                for issue in self.issues:
                    await self._refresh_management_holds([issue], snapshots={issue.id:(issue, [])})
                    decisions.append((issue.id, self._is_eligible(issue)))

            async def _refresh_management_holds(self, candidates, *, snapshots=None):
                if candidates[0] is gated:
                    self._input_hold_repairs[gated.id] = 'existing hold'

            def _entry_state_for(self, issue):
                return 'investigate'

            def _states_for(self, issue):
                return {'investigate': plan_stage}

            def _has_slot(self):
                return not self.full, None

            def _is_eligible(self, issue):
                return not bool(issue.blocked_by)

            _dispatch = dispatch_spy
            _run_worker = AsyncMock()

        composition = NativeComposition(SimpleNamespace(routes={}), '/unused')
        from uif.stokowski_cloudflare.stock_codex import StockCodexBinding
        composition.managed_codex = StockCodexBinding.__new__(StockCodexBinding)
        original_reader = Mock()
        composition.selected = original_reader

        def protected_record():
            return verify_record(fixture.filename.read_bytes(), valid.id,
                schema=provisioning_fixture.module.PROVISIONING_SCHEMA, limit=65536,
                identity=fixture.native, epoch=2, workspace_id=plan.attempt.scope.key.workspace_id)

        def readback(project, issue_id, sha):
            if project != 'UIF' or issue_id != valid.id or sha != valid.scope or not fixture.filename.exists():
                return {}
            return protected_record()['admissions']

        composition.ordinary_admissions = readback
        original_reader.side_effect = lambda *args: bool(readback(args[0], args[1].id, args[2]))
        orchestration = SimpleNamespace(Orchestrator=Owner,
            MultiOrchestrator=type('Multi', (), {'start': AsyncMock()}), logger=Mock(),
            state_key=lambda x: x.lower())
        policy = dict(provider_mode='codex', projects=['UIF'], accounts=dict(zip(launcher.PROJECTS, (d * 32 for d in 'abcde'))), admissions={})
        original = Owner._refresh_management_holds
        self.enterContext(patch.object(launcher, '_protected_json', return_value=policy))
        self.enterContext(patch.object(launcher, 'install_native_runner'))
        launcher.configure(SimpleNamespace(), orchestration, SimpleNamespace(scope=lambda x: x.scope),
            policy=Path('/unused'), database=fixture.workspace / 'budget.sqlite',
            authority_lifecycle=composition, ordinary_owner_admission=port)
        return fixture, Owner, decisions, (held, liar, gated, valid), protected_record, original, dispatch_spy

    async def test_fresh_candidate_uses_owner_publication_and_only_existing_readback_admits(self):
        hints = []
        async def owner_port(hint):
            hints.append(hint)
            candidate = asdict(hint)
            self.assertEqual(set(candidate), {'project', 'issue_id', 'scope_sha256'})
            if hint.issue_id == held.id:
                raise Hold('fixture_original_held')
            if hint.issue_id == liar.id:
                return {'admitted':True, 'workspace':'/untrusted/fake'}
            self.assertEqual(candidate, {'project':'UIF','issue_id':valid.id,'scope_sha256':valid.scope})
            # Exercise the real owner writer behind the fixture's separate
            # Control transport; the native caller cannot supply owner inputs.
            fixture.publish()
            return None

        fixture, Owner, decisions, issues, protected_record, _, dispatch_spy = self.setup_native(port=owner_port)
        held, liar, gated, valid = issues
        owner = Owner()
        self.assertTrue(owner._uif_fresh_ordinary_candidate(valid))
        self.assertFalse(owner._is_eligible(valid))
        self.assertFalse(owner._uif_fresh_ordinary_candidate(gated))
        await owner._tick()
        self.assertEqual([hint.issue_id for hint in hints], [held.id, liar.id, valid.id])
        self.assertEqual(decisions, [(held.id,False),(liar.id,False),(gated.id,False),(valid.id,True)])
        self.assertEqual(fixture.calls.count('/v1/grant'), 1)
        actual = protected_record()
        self.assertEqual(actual['assignment']['workspace_binding']['device'], fixture.path.stat().st_dev)
        self.assertEqual(actual['assignment']['workspace_binding']['inode'], fixture.path.stat().st_ino)
        self.assertEqual(actual['grant_sha256'], digest(fixture.original.body()['grant']))
        self.assertFalse(owner._uif_fresh_ordinary_candidate(valid))
        dispatch_spy.assert_not_called()

        hints.clear()
        await owner._tick()
        self.assertEqual([hint.issue_id for hint in hints], [held.id, liar.id])
        self.assertEqual(fixture.calls.count('/v1/grant'), 1)
        hints.clear()
        owner.paused = True
        await owner._tick()
        await Owner('Future')._tick()
        owner.paused = False
        owner.full = True
        await owner._tick()
        self.assertEqual(hints, [])

    async def test_uninjected_seam_does_not_patch_native_or_publish(self):
        fixture, Owner, decisions, _, _, original, _ = self.setup_native()
        self.assertIs(Owner._refresh_management_holds, original)
        await Owner()._tick()
        self.assertTrue(all(not bound for _, bound in decisions))
        self.assertEqual(fixture.calls, [])
        self.assertFalse(fixture.filename.exists())
