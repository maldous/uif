"""Selected Core still owns candidate eligibility and historical claims."""
from dataclasses import replace
from types import SimpleNamespace
from unittest import TestCase

from stokowski.config import LinearStatesConfig, ProjectConfig, StateConfig, state_key
from stokowski.models import BlockerRef, Issue
from stokowski.orchestrator import Orchestrator

from uif.handoff_store import Hold
from uif.stokowski_foo_issue_selection import FooFreshIssueSelection


class FooIssueSelectionTest(TestCase):
    def setUp(self):
        self.stage = StateConfig(name='investigate', runner='roster', session='fresh')
        self.cfg = ProjectConfig(name='UIF', linear_states=LinearStatesConfig(todo='Queued'),
                                 states={'investigate': self.stage})
        self.owner = SimpleNamespace(project_name='UIF', cfg=self.cfg, running={},
                                     claimed=set(), retry_attempts={}, _pending_gates={}, completed=set())
        self.policy = FooFreshIssueSelection('UIF', ready_aliases=('Ready',))
        self.first = Issue('88355cd9-38f2-4abe-b9c7-9183c91abb59', 'UIF-21', 'one', state='Queued')
        self.second = Issue('08ab3fc7-bec3-4e9d-b383-754d0c325c16', 'UIF-22', 'two', state='Ready')

    def fresh(self, issue, **kw):
        return (Orchestrator._is_eligible(self.owner, issue)
                and self.policy.allows_status(self.owner, issue, state_key=state_key, **kw)
                and self.policy.allows_stage(self.stage))

    def test_fresh_issue_selection_has_no_compiled_issue_or_runner(self):
        self.assertTrue(self.fresh(self.first))
        self.assertTrue(self.fresh(self.second))
        self.assertTrue(self.policy.allows_stage(replace(self.stage, runner='independent-remote')))
        self.assertFalse(self.policy.allows_stage(replace(self.stage, admission_review=True)))
        self.assertFalse(self.policy.allows_stage(replace(self.stage, publication={'role': 'publish'})))
        self.assertFalse(self.policy.allows_stage(replace(self.stage, session='inherit')))

    def test_workflow_controls_ready_and_terminal_vocabulary(self):
        self.cfg.linear_states.todo = 'Awaiting change'
        self.assertFalse(self.fresh(self.first))
        self.first.state = 'Awaiting change'
        self.assertTrue(self.fresh(self.first))
        self.cfg.linear_states.terminal = ['Awaiting change']
        self.assertFalse(self.fresh(self.first))
        self.first.state = self.cfg.linear_states.active
        self.assertTrue(self.fresh(self.first))
        self.assertFalse(self.fresh(self.first, include_active=False))
        self.owner.project_name = 'OffMenu'
        self.assertFalse(self.fresh(self.first))

    def test_held_issue_does_not_hold_peer_and_retry_identity_stays_core_owned(self):
        self.second.blocked_by = [BlockerRef(self.first.id, self.first.identifier, 'Queued')]
        self.assertFalse(self.fresh(self.second))
        self.assertTrue(self.fresh(self.first))
        self.owner.claimed.add(self.first.id)
        entry = self.owner.retry_attempts[self.first.id] = object()
        self.assertFalse(self.fresh(self.first))
        self.assertFalse(Orchestrator._is_eligible(self.owner, self.first, retry_entry=object()))
        self.assertTrue(Orchestrator._is_eligible(self.owner, self.first, retry_entry=entry))
        self.second.blocked_by[0].state = 'Done'
        self.assertTrue(self.fresh(self.second))

    def test_protected_alias_validation(self):
        for project, statuses in ((' UIF', ()), ('UIF', ['Ready']), ('UIF', ('',))):
            with self.assertRaises(Hold):
                FooFreshIssueSelection(project, statuses)
