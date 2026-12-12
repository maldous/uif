"""Synthetic rotation checks using the protected publication/readback primitives."""
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timezone
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import test_stokowski_foo_writable_policy as writable_fixture
from uif import stokowski_foo_expired_plan as rotation
from uif.handoff_store import Hold, digest, wire
from uif.stokowski_cloudflare.ordinary_provisioning import _publish_at, _read_record_at


class ExpiredPlanTests(TestCase):
    def setUp(self):
        prior = writable_fixture.FooWritablePolicyTest()
        prior.setUp()
        self.addCleanup(prior.doCleanups)
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.config = SimpleNamespace(installation_sha256=prior.installation, release_sha256='a' * 64,
            plan_heads=self.root / 'heads', stage_policies=self.root / 'stages',
            plan_records=self.root / 'policies', workspace_root=prior.root)
        self.hint = prior.hint
        self.prior_grant = prior.approved.grant
        self.successor_grant = replace(self.prior_grant, valid_until=4000)
        self.now = self.prior_grant.valid_until
        self.observed_source = prior.source.return_value
        self.source_checks = []

        @contextmanager
        def protected_fixture(root, uid):
            self.assertIn(root, (self.config.plan_heads, self.config.stage_policies, self.config.plan_records))
            fd = os.open(root, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
            try:
                yield fd
            finally:
                os.close(fd)

        self.enterContext(patch.object(rotation, '_protected_directory', protected_fixture))
        self.enterContext(patch.object(rotation, '_publish_at',
            side_effect=lambda fd, name, raw, uid: _publish_at(fd, name, raw, os.getuid())))
        self.enterContext(patch.object(rotation, '_read_record_at',
            side_effect=lambda fd, name, uid: _read_record_at(fd, name, os.getuid())))
        self.enterContext(patch.object(rotation.os, 'getresuid', return_value=(0, 0, 0)))

        def stage(grant):
            return dict(schema='uif.normal-delivery-policy/1',
                installation_sha256=prior.installation, entries=[dict(issue_id=self.hint.issue_id,
                    scope_sha256=self.hint.scope_sha256, author_grant_sha256=digest(grant.body()['grant']),
                    request_id='stage-original', stage_attempts=[['investigate', grant.attempt_id],
                        ['independent-review', 'review-original'], ['publish', 'publish-original']],
                    allow_comments=True, allow_uploads=False)])

        old_docs = [prior.envelope, stage(self.prior_grant)]
        new_plan = deepcopy(prior.envelope)
        new_plan['entries'][0]['ordinary']['grant']['valid_until'] = self.successor_grant.valid_until
        new_plan['entries'][0]['decision_sha256'] = digest(
            replace(prior.approved, grant=self.successor_grant).proof())
        new_docs = [new_plan, stage(self.successor_grant)]
        self.subject = digest(dict(project=self.hint.project, issue_id=self.hint.issue_id,
                                   scope_sha256=self.hint.scope_sha256))
        self.approvals = tuple(dict(schema='uif.foo-approved-plan-inbox/1',
            installation_sha256=prior.installation, release_sha256=self.config.release_sha256,
            subject_sha256=self.subject, approved_policy_sha256=digest(document), policy=document)
            for document in new_docs)
        plan_root, stage_root = self.config.plan_heads, self.config.stage_policies
        self.heads = [plan_root / (self.hint.issue_id + '.json'),
                      stage_root / ('head-' + self.hint.issue_id + '.json')]
        self.prior_policy_paths = [root / ('policy-' + digest(doc) + '.json')
            for root, doc in zip((self.config.plan_records, stage_root), old_docs)]
        self.old_heads = [rotation._head(self.hint, prior.installation, digest(doc), plan_records=directory)
            for doc, directory in zip(old_docs, (self.config.plan_records, None))]
        self.new_heads = [rotation._head(self.hint, prior.installation, digest(doc), plan_records=directory)
            for doc, directory in zip(new_docs, (self.config.plan_records, None))]
        raw_hashes = [sha256(raw).hexdigest() for raw in self.old_heads]
        self.archives = [root / f'expired-{self.hint.issue_id}-{pin}.json'
            for root, pin in zip((plan_root, stage_root), raw_hashes)]
        self.approval = dict(schema='uif.foo-approved-expired-plan-rotation/1',
            installation_sha256=prior.installation, release_sha256=self.config.release_sha256,
            subject_sha256=self.subject, prior_plan_head_sha256=raw_hashes[0],
            prior_stage_head_sha256=raw_hashes[1], prior_valid_until=self.prior_grant.valid_until,
            plan_policy_sha256=digest(new_docs[0]), stage_policy_sha256=digest(new_docs[1]),
            valid_until=3500)
        for path, raw in zip(self.heads + self.prior_policy_paths, self.old_heads + list(map(wire, old_docs))):
            self.write(path, raw)
        self.idle = True

    @staticmethod
    def write(path, raw):
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            path.chmod(0o600)
        path.write_bytes(raw)
        path.chmod(0o444)

    @contextmanager
    def guard(self, hint, approval, grants, identifiers):
        self.assertEqual(identifiers[0], identifiers[1])
        self.assertEqual([g.scope.key.issue_id for g in grants], [hint.issue_id] * 2)
        self.assertEqual((hint, approval), (self.hint, self.approval))
        yield lambda: self.idle

    def observe_source(self, source):
        self.source_checks.append(source)
        return self.observed_source

    def observe_retained(self, source):
        self.source_checks.append(source)
        return replace(self.observed_source, current_develop='f' * 40)

    def run_rotation(self, **overrides):
        ports = dict(config=self.config, hint=self.hint, read_rotation=lambda: self.approval,
            read_successor=lambda: self.approvals, observe_source=self.observe_source,
            observe_retained_source=self.observe_retained, guard=self.guard,
            clock=lambda: datetime.fromtimestamp(self.now, timezone.utc))
        return rotation.reconcile_foo_expired_plan(**(ports | overrides))

    def assert_old_pair(self):
        self.assertEqual([path.read_bytes() for path in self.heads], self.old_heads)
        self.assertFalse(any(path.exists() for path in self.archives))

    def test_archives_exact_heads_at_expiry_and_only_retires_the_issue(self):
        other = self.config.plan_heads / 'other.json'
        self.write(other, b'other issue')
        policies = [path.read_bytes() for path in self.prior_policy_paths]
        self.assertTrue(self.run_rotation())
        self.assertEqual([path.read_bytes() for path in self.archives], self.old_heads)
        self.assertFalse(any(path.exists() for path in self.heads))
        self.assertEqual([path.read_bytes() for path in self.prior_policy_paths], policies)
        self.assertEqual(other.read_bytes(), b'other issue')
        inode = [path.stat().st_ino for path in self.archives]
        self.assertTrue(self.run_rotation())
        self.write(self.heads[0], self.new_heads[0])
        self.assertTrue(self.run_rotation())  # Existing create-only adoption may have written one side.
        self.write(self.heads[1], self.new_heads[1])
        self.assertTrue(self.run_rotation())
        self.assertEqual([path.read_bytes() for path in self.heads], self.new_heads)
        self.assertEqual([path.stat().st_ino for path in self.archives], inode)

    def test_no_approval_live_grant_or_busy_original_never_archives(self):
        self.assertFalse(self.run_rotation(read_rotation=lambda: None))
        self.assert_old_pair()
        with self.assertRaises(Hold):
            self.run_rotation(guard=None)
        with self.assertRaises(Hold):
            self.run_rotation(guard=lambda *_: None)
        self.now -= 1
        with self.assertRaises(Hold):
            self.run_rotation()
        self.now += 1
        self.idle = False
        with self.assertRaises(Hold):
            self.run_rotation()
        self.assert_old_pair()

    def test_changed_release_late_approval_and_foreign_policy_never_archive(self):
        for change in ({'release_sha256': 'b' * 64}, {'valid_until': self.now},
                       {'prior_valid_until': self.now - 1}, {'subject_sha256': 'b' * 64}):
            with self.subTest(change=change), self.assertRaises(Hold):
                self.run_rotation(read_rotation=lambda: self.approval | change)
        changed = deepcopy(self.approvals)
        changed[1]['policy']['entries'][0]['author_grant_sha256'] = 'b' * 64
        changed_pin = changed[1]['approved_policy_sha256'] = digest(changed[1]['policy'])
        with self.assertRaises(Hold):
            self.run_rotation(read_rotation=lambda: self.approval | {'stage_policy_sha256': changed_pin},
                              read_successor=lambda: changed)
        self.assert_old_pair()

    def test_drift_in_either_retained_policy_holds_even_with_an_exact_head(self):
        for path in self.prior_policy_paths:
            raw = path.read_bytes()
            self.write(path, b'{"schema":"foreign"}')
            with self.subTest(path=path.name), self.assertRaises(Hold):
                self.run_rotation()
            self.assert_old_pair()
            self.write(path, raw)

    def test_lost_response_after_archive_and_after_first_removal_resume(self):
        publish = rotation._publish_at

        def lose_archive_response(fd, name, raw, uid):
            publish(fd, name, raw, uid)
            raise OSError('lost archive reply')

        with patch.object(rotation, '_publish_at', lose_archive_response), self.assertRaises(OSError):
            self.run_rotation()
        self.assertEqual([path.read_bytes() for path in self.heads], self.old_heads)
        self.assertEqual(self.archives[0].read_bytes(), self.old_heads[0])
        self.assertFalse(self.archives[1].exists())
        unlink = os.unlink

        def lose_removal_response(name, **kwargs):
            unlink(name, **kwargs)
            if name == self.heads[0].name:
                raise OSError('lost removal reply')

        with patch.object(rotation.os, 'unlink', lose_removal_response), self.assertRaises(OSError):
            self.run_rotation()
        self.assertFalse(self.heads[0].exists())
        self.assertEqual(self.heads[1].read_bytes(), self.old_heads[1])
        self.assertTrue(self.run_rotation())
        self.assertFalse(any(path.exists() for path in self.heads))

    def test_uncertain_prior_or_archive_holds_without_modifying_other_head(self):
        self.heads[0].unlink()
        with self.assertRaises(Hold):
            self.run_rotation()
        self.write(self.heads[0], self.old_heads[0])
        self.write(self.archives[0], b'wrong bytes')
        with self.assertRaises(Hold):
            self.run_rotation()
        self.assertEqual(self.heads[1].read_bytes(), self.old_heads[1])
        self.assertEqual(self.archives[0].read_bytes(), b'wrong bytes')
        self.assertFalse(self.archives[1].exists())

    def test_checks_busy_state_and_custody_again_at_effect_boundary(self):
        snapshots = iter((True, True, True, False))

        @contextmanager
        def loses_exclusion(*_):
            yield lambda: next(snapshots)

        with self.assertRaises(Hold):
            self.run_rotation(guard=loses_exclusion)
        self.assertEqual([path.read_bytes() for path in self.heads], self.old_heads)
        self.assertEqual([path.read_bytes() for path in self.archives], self.old_heads)
        stale = deepcopy(self.approvals)
        stale[0]['release_sha256'] = 'b' * 64
        approvals = iter((self.approvals, stale))
        with self.assertRaises(Hold):
            self.run_rotation(read_successor=lambda: next(approvals))
        self.assertEqual([path.read_bytes() for path in self.heads], self.old_heads)
