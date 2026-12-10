from dataclasses import asdict, replace
from hashlib import sha256
import unittest
from unittest.mock import patch

from uif.handoff_store import Hold, digest, wire
from uif.stokowski_cloudflare import ordinary_provisioning_caller as caller
from uif.stokowski_cloudflare.native_workspace_preparation import _git
from uif.stokowski_cloudflare.remote_authority import AuthorityUnavailable
import test_native_remote_authority as fixture
import test_ordinary_provisioning as writer_fixture


class WorkspaceOwnerTest(unittest.TestCase):
    def setUp(self):
        case = fixture.RealCheckoutTest()
        self.addCleanup(case.doCleanups)
        case.setUp()
        root = case.path.parent / 'native-root'
        root.mkdir(mode=0o700)
        self.journal = root.parent / 'original'
        self.journal.mkdir(mode=0o700)
        self.target = root / case.issue.identifier
        bundle = root.parent / 'source.bundle'
        _git(case.path, 'bundle', 'create', str(bundle), 'develop')
        plan = caller.OrdinaryPlan('OffMenu', case.issue.identifier, 'investigate',
            replace(case.grant, attempts=('ordinary',)))
        inputs = caller.ReviewedOrdinaryWorkspace(plan, bundle, sha256(bundle.read_bytes()).hexdigest(), '1'*64)
        self.inputs = replace(inputs, approved_workspace_sha256=digest(inputs.preimage()))
        self.action = caller.FixedOrdinaryWorkspaceCaller(original_directory=self.journal,
            workspace_roots={'OffMenu':root}, resolve_verified_workspace=lambda:self.inputs)

    def test_lost_reply_after_rename_reads_same_inode_without_replacement(self):
        real = caller.place_prepared_workspace
        def lose(*args):
            real(*args)
            raise OSError('fixture lost placement reply')
        with patch.object(caller, 'place_prepared_workspace', side_effect=lose) as move:
            with self.assertRaises(OSError):
                self.action()
            self.assertEqual(move.call_count, 1)
        inode = self.target.stat().st_ino
        with patch.object(caller, 'prepare_detached_workspace') as prepare, \
                patch.object(caller, 'place_prepared_workspace') as move:
            retained = self.action()
        prepare.assert_not_called()
        move.assert_not_called()
        self.assertEqual(retained['workspace']['inode'], inode)
        self.assertEqual(retained['workspace_receipt_sha256'], digest(retained['workspace']))

    def test_interruption_before_rename_reuses_same_prepared_stage(self):
        with patch.object(caller, 'place_prepared_workspace',
                          side_effect=OSError('fixture interruption')) as move:
            with self.assertRaises(OSError):
                self.action()
            stage = move.call_args.args[1]
        inode = stage.stat().st_ino
        with patch.object(caller, 'prepare_detached_workspace') as prepare:
            result = self.action()
        prepare.assert_not_called()
        self.assertFalse(stage.exists())
        self.assertEqual(result['workspace']['inode'], inode)
        self.assertEqual(self.target.stat().st_ino, inode)

    def test_unknown_preparation_is_never_replayed(self):
        with patch.object(caller, 'prepare_detached_workspace', side_effect=OSError('fixture loss')) as prepare:
            with self.assertRaises(OSError):
                self.action()
            with self.assertRaisesRegex(Hold, 'ordinary_workspace_stage_outcome_unknown'):
                self.action()
        self.assertEqual(prepare.call_count, 1)
        self.assertFalse(self.target.exists())

    def test_workspace_observer_never_places_or_recreates_a_workspace(self):
        self.assertIsNone(self.action.observe_retained())
        exact = self.action()
        self.assertEqual(self.action.observe_retained(), exact)
        separate = self.target.with_name('saved-final')
        self.target.rename(separate)
        with patch.object(caller, 'place_prepared_workspace') as place:
            with self.assertRaisesRegex(Hold, 'placement_ambiguous'):
                self.action.observe_retained()
            place.assert_not_called()
        self.assertFalse(self.target.exists())

    def test_retained_metadata_survives_owned_stage_files_but_is_not_fresh_admission(self):
        exact = self.action()
        before = {p.name:p.read_bytes() for p in self.journal.iterdir()}
        (self.target / '.stokowski').mkdir()
        (self.target / '.stokowski/settlement.json').write_text('{"phase":"report-unknown"}')
        (self.target / 'authored-change.txt').write_text('candidate postimage')
        with self.assertRaises(Hold):
            self.action.observe_retained()
        self.assertEqual(self.action.observe_retained(metadata_only=True),exact)
        self.assertEqual(before,{p.name:p.read_bytes() for p in self.journal.iterdir()})
        saved = self.target.with_name('prior-original')
        self.target.rename(saved)
        self.target.mkdir(mode=0o700)
        with self.assertRaisesRegex(Hold,'retained_identity_changed'):
            self.action.observe_retained(metadata_only=True)

    def test_wrong_approved_bundle_does_not_reserve(self):
        self.inputs = replace(self.inputs, bundle_sha256='0'*64)
        with self.assertRaisesRegex(Hold, 'ordinary_workspace_verified_inputs'):
            self.action()
        self.assertEqual(list(self.journal.iterdir()), [])


class ProvisioningOwnerTest(unittest.TestCase):
    def test_lost_grant_observes_same_original_and_never_publishes_unverified(self):
        case = writer_fixture.OrdinaryProvisioningTest()
        self.addCleanup(case.doCleanups)
        case.setUp()
        reviewed = caller.ReviewedOrdinaryProvisioning(case.plan, case.original, wire(case.observed),
            digest({'plan':asdict(case.plan), 'grant':case.original.body(), 'workspace':case.observed}))
        current = [reviewed]
        action = caller.FixedOrdinaryProvisioningCaller(case.writer,
            original_directory=case.journal, resolve_verified_provisioning=lambda:current[0])
        def lose():
            raise AuthorityUnavailable('fixture loss')
        case.submit = lose
        with self.assertRaises(AuthorityUnavailable):
            action()
        self.assertFalse(case.filename.exists())
        changed = replace(case.plan, attempt=replace(case.plan.attempt, scope_sha256='0'*64))
        current[0] = replace(reviewed, plan=changed,
            approved_sha256=digest({'plan':asdict(changed), 'grant':case.original.body(),
                                    'workspace':case.observed}))
        with self.assertRaisesRegex(Hold, 'ordinary_owner_original_changed'):
            action()
        current[0] = reviewed
        case.known = {'grant_sha256':digest(case.original.body()['grant'])}
        self.assertTrue(action()['created'])
        self.assertFalse(action()['created'])
        self.assertEqual(case.calls.count('/v1/grant'), 1)
