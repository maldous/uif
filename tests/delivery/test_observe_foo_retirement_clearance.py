"""Exercise the evidence collector with protected retirement fixtures and no services."""
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import test_stokowski_foo_metadata_retirement as metadata_fixture
from tools.delivery import observe_foo_retirement_clearance as observer
from uif import stokowski_foo_retirement_owner as owner
from uif.handoff_store import Hold, digest, wire
from uif.stokowski_foo_expired_plan import _completion_name
from uif.stokowski_foo_retirement_fence import SCHEMA


class RetirementEvidenceTests(TestCase):
    def setUp(self):
        fixture = self.fixture = metadata_fixture.SourceMetadataRetirement()
        fixture.addCleanup, fixture.enterContext = self.addCleanup, self.enterContext
        fixture.setUp()
        self.staged = fixture.stage_same_scope()
        config = fixture.config
        self.profile = dict(schema='uif.foo-normal-source-owner-profile/1',
            installation_sha256=config.installation_sha256, release_sha256=config.release_sha256)
        self.metadata = dict(schema='uif.foo-source-metadata/1', owner_sha256='a' * 64,
            source_profile_sha256=digest(self.profile), approval_root=str(fixture.plan_inbox),
            stage_approval_root=str(fixture.stage_inbox))
        native, control = dict(source_records=str(fixture.retained_records)), dict(coordinator_epoch=4)
        enrolled = dict(units={role: role + '.service' for role in sorted(owner._ROLES)},
            native_material=dict(path='/native', sha256=digest(native)),
            control_material=dict(path='/control', sha256=digest(control)))
        self.references = {name: dict(path='/' + name, sha256=pin) for name, pin in (
            ('configuration', 'a' * 64), ('profile', digest(self.profile)),
            ('metadata', digest(self.metadata)), ('retirement-enrollment', digest(enrolled)))}
        database_pair = {role: fixture.root / (role + '.sqlite') for role in ('candidate', 'standby')}
        self.owner = SimpleNamespace(control=control, native=native, enrollment=enrolled,
            databases=database_pair, records=fixture.retained_records, fence=fixture.root / 'fence')
        pinned = dict(profile=self.profile, metadata=self.metadata, native=native, control=control,
                      **{'retirement-enrollment': enrolled})
        self.read_pin = self.enterContext(patch.object(observer, '_pinned',
            side_effect=lambda reference, **_: pinned[Path(reference['path']).name]))
        self.enterContext(patch.object(observer, 'read_foo_normal_owner_configuration', return_value=config))
        self.enterContext(patch.object(observer, 'RetirementOwner', return_value=self.owner))
        self.enterContext(patch.object(observer, 'bind_native_publisher_source_client', return_value=fixture.observe_current))
        self.enterContext(patch.object(observer, 'bind_retained_author_source_reader', return_value=lambda _: fixture.old_checkout))
        self.enterContext(patch.object(observer, 'protected_record', side_effect=lambda path: json.loads(path.read_bytes())))
        read_at = observer._read_record_at
        self.enterContext(patch.object(observer, '_read_record_at', side_effect=lambda fd, name, uid: read_at(fd, name, os.getuid())))

        @contextmanager
        def directory(path, uid):
            fd = os.open(path, os.O_DIRECTORY | os.O_RDONLY)
            try:
                yield fd
            finally:
                os.close(fd)

        @contextmanager
        def read_fence(*, exclusive):
            self.assertFalse(exclusive)
            yield lambda: dict(schema=SCHEMA, installation_sha256=config.installation_sha256,
                               release_sha256=config.release_sha256)

        self.enterContext(patch.object(observer, '_protected_directory', side_effect=directory))
        self.enterContext(patch.object(observer, 'retirement_lock', side_effect=read_fence))
        self.processes = {role: dict(unit=unit, pid=i + 10, invocation=f'{i:032x}', argv_sha256='e'*64)
                          for i, (role, unit) in enumerate(enrolled['units'].items())}
        self.enterContext(patch.object(observer, '_observe_participant', side_effect=lambda role, *_: self.processes[role]))
        self.source_args = self.enterContext(patch.object(observer, '_source_arguments', wraps=self.check_source_refs))
        self.state = dict(projects=[dict(name='UIF', paused=True, counts=dict(tracked_tasks=0, gates=0, queued=0))],
            pool=dict(global_running=0, projects=[dict(name='UIF', paused=True, running=0)]),
            running=[], retrying=[], queued=[], gates=[], counts=dict(gates=0))
        self.enterContext(patch.object(observer, '_native_state', return_value=self.state))
        self.store = self.enterContext(patch.object(observer, 'verify_retirement_stores', return_value=True))
        self.inventory = dict(opaque_native_directories=['private-folder'], opaque_source_bundles=['private-bundle'])
        self.inventory_read = self.enterContext(patch.object(observer, '_retirement_custody_inventory',
                                                            return_value=self.inventory))
        self.options = dict(references=self.references, issue_id=fixture.hint.issue_id, scope_sha256=fixture.hint.scope_sha256,
            rotation_sha256=digest(fixture.approval), clock=lambda: datetime.fromtimestamp(2001, timezone.utc))

    def check_source_refs(self, identity, references):
        self.assertEqual(identity, self.processes['source'])
        self.assertEqual(references, self.references)

    def test_reads_exact_staged_pair_and_emits_redacted_evidence_only(self):
        fixture = self.fixture
        paths = (*fixture.heads, *fixture.prior_policies, fixture.rotation_path, *self.staged)
        before = {path: path.read_bytes() for path in paths}
        evidence = observer.observe(**self.options)
        self.assertEqual(evidence['schema'], 'uif.foo-retirement-clearance-evidence/1')
        self.assertFalse(evidence['effects'])
        self.assertEqual(evidence['rotation_sha256'], digest(fixture.approval))
        self.assertEqual(evidence['inventory_sha256'], digest(self.inventory))
        self.assertEqual(evidence['opaque_native_count'], 1)
        self.assertEqual(evidence['opaque_source_bundle_count'], 1)
        self.assertNotIn('private-folder', json.dumps(evidence))
        self.assertNotIn('private-bundle', json.dumps(evidence))
        self.assertEqual(self.source_args.call_count, 2)
        self.assertEqual(self.store.call_count, 2)
        self.assertEqual(sum(call.kwargs.get('schema') == owner.ENROLLMENT_SCHEMA
                             for call in self.read_pin.call_args_list), 2)
        self.assertEqual(self.store.call_args.kwargs['databases'], self.owner.databases)
        self.assertEqual({path: path.read_bytes() for path in paths}, before)
        self.assertFalse(any(path.exists() for path in fixture.archives))

    def test_holds_different_rotation_inventory_drift_and_existing_completion(self):
        with self.assertRaisesRegex(Hold, 'rotation_pin'):
            observer.observe(**(self.options | {'rotation_sha256': '0' * 64}))
        self.inventory_read.side_effect = [self.inventory, self.inventory | {'opaque_native_directories': []}]
        with self.assertRaisesRegex(Hold, 'observer_changed'):
            observer.observe(**self.options)
        fixture = self.fixture
        fixture.write(fixture.config.plan_heads / _completion_name(fixture.hint, fixture.approval), b'occupied')
        with self.assertRaisesRegex(Hold, 'rotation_complete'):
            observer.observe(**self.options)

    def test_partial_retirement_requires_both_exact_archives(self):
        fixture = self.fixture
        fixture.write(fixture.archives[0], fixture.old_heads[0])
        fixture.heads[0].unlink()
        with self.assertRaisesRegex(Hold, 'observer_partial'):
            observer.observe(**self.options)
        fixture.write(fixture.archives[1], fixture.old_heads[1])
        self.assertEqual(observer.observe(**self.options)['status'], 'observed')
        self.assertFalse(fixture.heads[0].exists())
        self.assertEqual(fixture.heads[1].read_bytes(), fixture.old_heads[1])

    def test_changed_scope_reads_prior_from_exact_heads_and_successor_from_main_inbox(self):
        fixture = self.fixture
        old_hint = replace(fixture.hint, scope_sha256='7' * 64)
        policies = fixture.policies(fixture.old_checkout, 2000, 'prior', old_hint)
        old_heads = fixture.render_heads(policies, old_hint)
        for path, raw in zip(fixture.heads, old_heads):
            fixture.write(path, raw)
        for directory, policy in zip((fixture.config.plan_records, fixture.config.stage_policies), policies):
            fixture.write(directory / ('policy-' + digest(policy) + '.json'), wire(policy))
        for main, staged in zip(fixture.approval_files, self.staged):
            fixture.write(main, staged.read_bytes())
            staged.unlink()
        rotation = fixture.approval | dict(prior_plan_head_sha256=sha256(old_heads[0]).hexdigest(),
                                          prior_stage_head_sha256=sha256(old_heads[1]).hexdigest())
        fixture.write(fixture.rotation_path, wire(rotation))
        evidence = observer.observe(**(self.options | {'rotation_sha256': digest(rotation)}))
        self.assertEqual(evidence['prior_policy_sha256'], [digest(policy) for policy in policies])
        self.assertEqual(evidence['successor_policy_sha256'],
                         [rotation['plan_policy_sha256'], rotation['stage_policy_sha256']])
        self.assertEqual(tuple(path.read_bytes() for path in fixture.heads), old_heads)


class ParticipantBoundaryTests(TestCase):
    def test_mutation_guard_requires_source_process_itself(self):
        row = dict(unit='source.service', pid=os.getpid() + 1, invocation='a' * 32, argv_sha256='b' * 64)
        with patch.object(owner, '_observe_participant') as read:
            with self.assertRaisesRegex(Hold, 'foo_retirement_source'):
                owner._participant('source', row, 0, None, None, {})
            read.assert_not_called()

    def test_observer_requires_exact_source_args_and_rejects_duplicates(self):
        refs = {'profile': {'path': '/etc/uif/profile', 'sha256': 'b' * 64}}
        raw = b'python\0/opt/source.py\0--profile\0/etc/uif/profile\0--profile-sha256=' + b'b'*64 + b'\0'
        for candidate, duplicate in ((raw, False), (raw + b'--profile=/alternate\0', True)):
            with patch.object(Path, 'open', return_value=BytesIO(candidate)):
                identity = dict(pid=1, argv_sha256=sha256(candidate).hexdigest())
                if duplicate:
                    with self.assertRaisesRegex(Hold, 'source_arguments'):
                        observer._source_arguments(identity, refs)
                else:
                    observer._source_arguments(identity, refs)
