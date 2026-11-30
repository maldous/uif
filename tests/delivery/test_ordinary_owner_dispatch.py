from dataclasses import replace
import unittest
from unittest.mock import patch

from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare import ordinary_owner_dispatch as dispatch
from uif.stokowski_cloudflare import ordinary_provisioning_caller as caller
import test_ordinary_provisioning_caller as workspace_fixture


class WorkspaceDispatchTest(unittest.TestCase):
    def setUp(self):
        self.case = case = workspace_fixture.WorkspaceOwnerTest()
        self.addCleanup(case.doCleanups)
        case.setUp()
        self.first = case.inputs
        plan = self.first.plan
        scope = replace(plan.attempt.scope, key=replace(plan.attempt.scope.key,
                        issue_id='00000000-0000-4000-8000-000000000078'))
        second = replace(self.first, plan=replace(plan, project='Third',
                         issue_identifier='TEST-78', attempt=replace(plan.attempt, scope=scope)))
        self.second = replace(second, approved_workspace_sha256=digest(second.preimage()))
        third = case.target.parent.parent / 'third-root'
        third.mkdir(mode=0o700)
        self.selected = self.first
        self.action = dispatch.mount_workspace_owner(root=case.journal,
            workspace_roots={plan.project: case.target.parent, 'Third': third},
            resolve_reviewed=lambda: self.selected)

    def test_two_originals_one_mount_lost_reply_does_not_duplicate_or_block_peer(self):
        real = caller.place_prepared_workspace
        def lose(*args):
            real(*args)
            raise OSError('lost placement receipt')
        with patch.object(caller, 'place_prepared_workspace', side_effect=lose) as place:
            with self.assertRaises(OSError):
                self.action()
            self.assertEqual(place.call_count, 1)
        original_inode = self.case.target.stat().st_ino
        self.selected = self.second
        other = self.action()
        self.assertNotEqual(original_inode, other['workspace']['inode'])
        self.assertEqual(len(list(self.case.journal.iterdir())), 2)

        self.selected = self.first
        with patch.object(caller, 'prepare_detached_workspace') as prepare:
            replay = self.action()
        prepare.assert_not_called()
        self.assertEqual(replay['workspace']['inode'], original_inode)

    def test_changed_original_does_not_rekey_and_disabled_project_does_not_touch_store(self):
        self.action()
        changed = replace(self.first, bundle_sha256='f'*64)
        self.selected = replace(changed, approved_workspace_sha256=digest(changed.preimage()))
        with self.assertRaisesRegex(Hold, 'ordinary_owner_original_changed'):
            self.action()
        disabled = replace(self.second, plan=replace(self.second.plan, project='Disabled'))
        self.selected = replace(disabled, approved_workspace_sha256=digest(disabled.preimage()))
        with self.assertRaisesRegex(Hold, 'ordinary_dispatch_workspace'):
            self.action()
        self.assertEqual(len(list(self.case.journal.iterdir())), 1)
