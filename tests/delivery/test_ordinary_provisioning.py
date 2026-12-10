"""Offline exact grant and protected publication tests; no live transport."""
from contextlib import contextmanager
from dataclasses import asdict, replace
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from uif.effect_authority import AuthorityIdentity, Scope, SourcePin
from uif.handoff_store import Hold, decode, digest
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare import ordinary_provisioning as module
from uif.stokowski_cloudflare.ordinary_grant_caller import FirstOrdinaryGrant, FixedOrdinaryGrantCaller
from uif.stokowski_cloudflare.remote_authority import AccessTransport, AuthorityUnavailable, NativeAssignment


class OrdinaryProvisioningTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        directory = Path(tmp.name)
        self.journal = directory / 'journal'
        self.journal.mkdir(mode=0o700)
        self.records = directory / 'records'
        self.records.mkdir(mode=0o755)
        self.workspace = directory / 'workspace'
        self.workspace.mkdir(mode=0o700)
        self.path = self.workspace / 'UIF-1'
        self.path.mkdir(mode=0o700)
        self.observed = {'path':str(self.path), 'device':self.path.stat().st_dev,
                         'inode':self.path.stat().st_ino, 'git_config_sha256':'1'*64,
                         'prepared_tree_sha256':'2'*64}
        self.native = AuthorityIdentity('authority','a'*64,'b'*64,'native')
        self.control = replace(self.native, session_id='control')
        self.realm = 'c'*64
        scope = Scope('uif-repo', LinearKey(*(f'00000000-0000-0000-0000-00000000000{i}' for i in range(1,4))))
        source = SourcePin('maldous/uif','develop','a'*40,'b'*40,'c'*40)
        self.plan = module.OrdinaryPlan('UIF','UIF-1','investigate',
            NativeAssignment(scope, source, 'd'*64, 'e'*64, 2, ('attempt',)))
        self.original = FirstOrdinaryGrant('grant-1', scope, source, 'native', 'attempt',
            'd'*64, 1800000000, 'f'*64, 16384)
        self.filename = self.records / (scope.key.issue_id + '.json')
        self.binding = {'project':'UIF','workspace_id':scope.key.workspace_id,
                        'project_id':scope.key.project_id,'repository_id':scope.repository_id,
                        'repository':source.repository}
        self.known = None
        self.calls = []
        self.submit = lambda: {'grant_sha256':digest(self.original.body()['grant'])}
        transport = AccessTransport('https://example.com','/unused')
        transport.request = self.request
        caller = FixedOrdinaryGrantCaller(transport, control_identity=self.control,
            original_directory=self.journal, installation_sha256=self.realm)
        self.writer = module.OrdinaryProvisioner(caller, identity=self.native, installation_sha256=self.realm,
            workspace_roots={'UIF':str(self.workspace)}, workspace_uid=os.geteuid())

        @contextmanager
        def isolated_directory(path, uid):
            self.assertEqual(path, module.PROVISIONING_ROOT)
            self.assertEqual(uid, 0)
            fd = os.open(self.records, os.O_DIRECTORY | os.O_RDONLY)
            try:
                yield fd
            finally:
                os.close(fd)

        raw_read, raw_publish = module._read_record_at, module._publish_at
        for name, replacement in [
            ('_protected_directory', isolated_directory),
            ('_read_record_at', lambda fd, name, uid: raw_read(fd, name, os.geteuid())),
            ('_publish_at', lambda fd, name, raw, uid: raw_publish(fd, name, raw, os.geteuid())),
        ]:
            patcher = patch.object(module, name, replacement)
            patcher.start()
            self.addCleanup(patcher.stop)

    def request(self,path,body=None,**kwargs):
        self.calls.append(path)
        if path == '/v1/status':
            return {**asdict(self.control), 'role':'control', 'installation_sha256':self.realm,
                    'commissioned_sha256':self.realm, 'stopped':False, 'coordinator_epoch':2}
        if path == '/v1/project/read':
            self.assertEqual(body, {'project':'UIF'})
            return {'binding':self.binding,'evidence_sha256':'f'*64}
        if path == '/v1/transition/original':
            return self.known
        self.assertEqual(path, '/v1/grant')
        self.assertEqual(body, self.original.body())
        self.assertIsNone(body['previous_sha256'])
        self.assertFalse(body['grant']['allow_comments'])
        self.assertFalse(body['grant']['allow_uploads'])
        return self.submit()

    def publish(self):
        return self.writer(self.plan, self.original, self.observed)

    def test_exact_envelope_write_and_idempotent_repeat_without_new_grant(self):
        result = self.publish()
        self.assertTrue(result['created'])
        self.assertEqual(stat.S_IMODE(self.filename.stat().st_mode), 0o444)
        retained = decode(self.filename.read_bytes())
        self.assertEqual(result['provisioning_sha256'], digest(retained))
        self.assertEqual(retained['scope'], asdict(self.plan.attempt.scope))
        self.assertEqual(retained['authority'], asdict(self.native))
        self.assertEqual(retained['assignment']['workspace_binding']['original_claim_id'],
                         self.plan.attempt.claim(self.native).request_id)
        self.assertEqual(retained['assignment']['project'], 'UIF')
        self.assertEqual(retained['admissions']['investigate']['write_roots'], [])
        self.assertEqual(self.publish(), {**result, 'created':False})
        self.assertEqual(self.calls.count('/v1/grant'), 1)
        with self.assertRaisesRegex(Hold, 'ordinary_provisioning_original_changed'):
            self.writer(replace(self.plan, attempt=replace(self.plan.attempt, scope_sha256='9'*64)),
                        self.original, self.observed)
        self.assertEqual(self.calls.count('/v1/grant'), 1)

    def test_exact_writer_bytes_are_consumed_and_one_bad_issue_is_isolated(self):
        from uif.handoff_store import wire
        from uif.stokowski_cloudflare import native_provisioned_assignments as consumer
        self.publish()
        raw = self.filename.read_bytes()
        issue = self.plan.attempt.scope.key.issue_id
        context = {'schema': module.PROVISIONING_SCHEMA, 'limit': module.PROVISIONING_LIMIT,
                   'identity': self.native, 'epoch': 2,
                   'workspace_id': self.plan.attempt.scope.key.workspace_id}
        good = consumer.verify_record(raw, issue, **context)
        self.assertEqual(good['grant_sha256'], digest(self.original.body()['grant']))
        self.assertEqual(good['admissions']['investigate']['attempt'], self.original.attempt_id)
        self.assertRaises(Hold, consumer.verify_record, wire({**good, 'coordinator_epoch': 3}),
                          issue, **context)
        with patch.object(consumer, '_read', return_value=raw):
            status = {'role':'native', 'stopped':False, 'coordinator_epoch':2,
                      'installation_sha256':self.realm, 'commissioned_sha256':self.realm}
            lookup = lambda uid: consumer.owner_record(self.records, uid, status=lambda:status, **context)
            self.assertEqual(lookup(issue), good)
            view = consumer.AssignmentView({'legacy': {'source':'original'}}, lookup,
                lambda: iter(('legacy', '00000000-0000-0000-0000-000000000099', issue)))
            self.assertEqual(dict(view.items()), {'legacy': {'source':'original'}, issue: good['assignment']})
            self.assertIsNone(view.get('00000000-0000-0000-0000-000000000099'))
            status['commissioned_sha256'] = 'a'*64
            self.assertIsNone(lookup(issue))
            self.assertEqual(dict(view.items()), {'legacy': {'source':'original'}})

    def test_exact_uif_assess_plan_round_trips_without_write_or_successor(self):
        from uif.handoff_store import wire
        from uif.stokowski_cloudflare import native_provisioned_assignments as consumer

        old = self.plan.attempt
        scope = Scope('1447590493', replace(old.scope.key,
            project_id='ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0'))
        plan = replace(self.plan, stage='assess', attempt=replace(old, scope=scope))
        original = replace(self.original, scope=scope)
        record = module.provisioning_record(plan, original, self.observed,
            identity=self.native, installation=self.realm, root=self.workspace)
        context = dict(schema=module.PROVISIONING_SCHEMA, limit=module.PROVISIONING_LIMIT,
            identity=self.native, epoch=2, workspace_id=scope.key.workspace_id)
        verified = consumer.verify_record(wire(record), scope.key.issue_id, **context)
        self.assertEqual(set(verified['admissions']), {'assess'})
        self.assertEqual(verified['admissions']['assess']['write_roots'], [])
        self.assertEqual(verified['assignment']['attempts'], ['attempt'])
        self.assertEqual(verified['assignment']['review_of'], {})
        verified['admissions']['assess']['write_roots'] = ['src']
        with self.assertRaisesRegex(Hold, 'ordinary_provisioning_admissions'):
            consumer.verify_record(wire(verified), scope.key.issue_id, **context)

    def test_assess_plan_rejects_other_project_repo_base_and_write_scope(self):
        old = self.plan.attempt
        scope = Scope('1447590493', replace(old.scope.key,
            project_id='ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0'))
        plan = replace(self.plan, stage='assess', attempt=replace(old, scope=scope))
        for attrs in (
            dict(project='OffMenu'),
            dict(attempt=old),
            dict(attempt=replace(plan.attempt, source=replace(old.source, branch='topic'))),
            dict(attempt=replace(plan.attempt, source=replace(old.source, repository='maldous/offmenu'))),
            dict(read_paths=('src',)),
            dict(stage='independent-review'),
        ):
            with self.subTest(attrs=attrs), self.assertRaises(Hold):
                replace(plan, **attrs)

    def test_release_candidates_do_not_check_realm_for_unrelated_or_finished_rows(self):
        from uif.stokowski_cloudflare import native_provisioned_assignments as consumer
        self.publish()
        issue = self.plan.attempt.scope.key.issue_id
        current = decode(self.filename.read_bytes())
        label = 'original_claim_id'
        bindings = {
            'pending': (issue, 'UIF', '.settled'),
            'released': ('00000000-0000-0000-0000-000000000091', 'UIF', '.released'),
            'unrelated': ('00000000-0000-0000-0000-000000000092', 'OffMenu', '.settled'),
            'not-yet': ('00000000-0000-0000-0000-000000000093', 'UIF', ''),
        }
        rows = {}
        for directory, (key, project, suffix) in bindings.items():
            path = self.records / directory / '.git/uif-original-effects'
            path.mkdir(parents=True)
            if suffix:
                (path / ('claim-original' + suffix)).touch()
            if suffix == '.released':
                (path / 'claim-original.settled').touch()
            rows[key] = {**current, 'project':project,
                'assignment': {**current['assignment'], 'workspace_binding': {
                    label:'claim-original', 'path':str(path.parent.parent)}}}

        status = Mock(return_value={'role':'native', 'stopped':False, 'coordinator_epoch':2,
            'installation_sha256':self.realm, 'commissioned_sha256':self.realm})
        def lookup(key, prefilter):
            return consumer.owner_record(self.records, key, schema=module.PROVISIONING_SCHEMA,
                limit=module.PROVISIONING_LIMIT, identity=self.native, epoch=2,
                workspace_id=self.plan.attempt.scope.key.workspace_id, status=status, prefilter=prefilter)
        view = consumer.AssignmentView({}, lookup, lambda: iter(rows))
        with patch.object(consumer, '_read', return_value=b'validated-in-this-unit'), \
                patch.object(consumer, 'verify_record', side_effect=lambda raw, key, **kw: rows[key]):
            self.assertEqual(list(view.pending_release_items('UIF', {})), [(issue, rows[issue]['assignment'])])
            status.assert_called_once_with()
            status.reset_mock()
            self.assertEqual(list(view.pending_release_items('UIF', {issue: object()})), [])
            status.assert_not_called()

    def test_unknown_grant_cannot_publish_and_retry_only_observes(self):
        def lost():
            raise AuthorityUnavailable('lost')
        self.submit = lost
        for _ in range(2):
            with self.assertRaisesRegex(AuthorityUnavailable, 'ordinary_grant_original_outcome_unknown'):
                self.publish()
        self.assertFalse(self.filename.exists())
        self.assertEqual(self.calls.count('/v1/grant'), 1)
        self.known = {'grant_sha256':digest(self.original.body()['grant'])}
        self.assertTrue(self.publish()['created'])
        self.assertEqual(self.calls.count('/v1/grant'), 1)

    def test_other_plan_shapes_fail_before_any_grant(self):
        for fields in ({'stage':'build'}, {'stage':'assess'}, {'read_paths':('docs/guide.md',)},
                       {'read_paths':('../private',)}, {'read_paths':[]}):
            with self.subTest(fields=fields), self.assertRaisesRegex(Hold, 'ordinary_provisioning_plan'):
                self.writer(replace(self.plan, **fields), self.original, self.observed)
        self.assertEqual(self.calls, [])
        self.assertFalse(self.filename.exists())

    def test_configured_but_disabled_project_has_no_provisioning_effect(self):
        with self.assertRaisesRegex(Hold, 'ordinary_provisioning_original_required'):
            self.writer(replace(self.plan, project='Future-Project'), self.original, self.observed)
        self.assertEqual(self.calls, [])
        self.assertFalse(self.filename.exists())

    def test_wrong_repo_and_wrong_inode_fail(self):
        with self.assertRaisesRegex(Hold, 'ordinary_provisioning_workspace_custody'):
            self.writer(self.plan, self.original, {**self.observed,'inode':self.observed['inode'] + 1})
        self.assertEqual(self.calls, [])
        self.binding['repository'] = 'owner/other'
        with self.assertRaisesRegex(Hold, 'ordinary_grant_project_binding_changed'):
            self.publish()
        self.assertNotIn('/v1/grant', self.calls)
        self.assertFalse(self.filename.exists())

    def test_existing_symlink_cannot_publish_or_grant(self):
        target = self.records / 'unrelated'
        target.write_text('preserve')
        self.filename.symlink_to(target)
        with self.assertRaises(OSError):
            self.publish()
        self.assertEqual(self.calls, [])
        self.assertEqual(target.read_text(), 'preserve')
