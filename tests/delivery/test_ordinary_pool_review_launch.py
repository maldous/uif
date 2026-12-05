import asyncio
from dataclasses import asdict, replace
from hashlib import sha256
import importlib.util
import os
from pathlib import Path
import sqlite3
import stat
from tempfile import TemporaryDirectory
import subprocess
import sys
from types import ModuleType
import unittest
import fcntl
from unittest.mock import AsyncMock, Mock, patch

from uif.effect_authority import Lease
from uif.handoff_store import Hold, decode, digest, wire
from uif.native_model_adapter import TurnKey
from uif.stokowski_cloudflare.ordinary_guarded_evaluator import GuardedEvaluatorProfile
from uif.stokowski_cloudflare.ordinary_native_source import NativeReviewPreparation
from uif.stokowski_cloudflare import ordinary_pool_review_launch as pool_launch
from uif.stokowski_cloudflare.ordinary_pool_review_launch import bind_native_report_launch, bind_pool_review_launch
from uif.stokowski_cloudflare.ordinary_review_worker import ReviewEvaluationRequest
from uif.stokowski_cloudflare.shared_admission import NativeClaim
from uif.stokowski_native_guarded_review import GuardedNativeReviewRequest
from uif.stokowski_native_provider_runner import ModelCall, NativeReviewReservation, NativeStage
import test_ordinary_review_evidence as fixtures


class PoolReviewLaunchTest(unittest.TestCase):
    def setUp(self):
        case = fixtures.OrdinaryReviewEvidenceTest(); case.setUp(); self.case = case
        self.tmp = TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.source = Path(self.tmp.name) / 'source'; self.source.mkdir()
        (self.source / 'approved.py').write_text('answer = 42\n')
        (self.source / '.git').mkdir(); (self.source / '.git' / 'credential').write_text('secret')
        (self.source / '.stokowski').mkdir(); (self.source / '.stokowski' / 'runtime').write_text('private')
        subprocess.run(['git', '-C', str(self.source), 'init', '-q'], check=True)
        subprocess.run(['git', '-C', str(self.source), 'add', 'approved.py'], check=True)
        self.profile = GuardedEvaluatorProfile(883, '1'*64, '2'*64, '3'*64, '4'*64,
            '5'*64, '/work', '/attempts', 'codex', 'medium')
        self.request = ReviewEvaluationRequest('f'*64, 'e'*64, case.signal, case.reviewer,
                                               self.profile.fingerprint())
        self.preparation = NativeReviewPreparation(
            self.request, case.current, case.signal, case.signal.fence.source,
            digest(asdict(case.signal.fence.source)),
            NativeClaim(case.signal.project, case.signal.attempt_id, Lease(case.signal.fence, 100)),
            self.source, 'a'*64)

    def test_seals_exact_launch_last_and_projects_only_source_files(self):
        root = Path(self.tmp.name) / 'roles'
        binding = {'mode':'native-review-read-only','write_roots':[],'read_roots':['/review'],
                   'source_sha256':self.preparation.source_sha256,
                   'resources':{'cpu_millis':100,'memory_bytes':1000}}
        prepared = bind_pool_review_launch(profile=self.profile,
            allow_review=True, root=root)(self.preparation, 'pool-lease', binding)
        launch = decode((root / prepared.runner_request['slot'] / 'launch.json').read_bytes())
        self.assertEqual(launch['schema'], 'uif-role-launch/3')
        self.assertEqual(launch['key'], {'original_id':self.request.original_id,
            'issue_id':self.case.signal.fence.scope.key.issue_id,
            'intent_sha256':digest({'schema':'uif.ordinary-review-guard-intent/1',
                'original_id':self.request.original_id, 'evaluation_sha256':digest(asdict(self.request)),
                'binding':binding}), 'lease_id':'pool-lease'})
        copied = root / prepared.runner_request['slot'] / 'projection'
        self.assertEqual((copied / 'approved.py').read_text(), 'answer = 42\n')
        self.assertFalse((copied / '.git').exists()); self.assertFalse((copied / '.stokowski').exists())
        self.assertEqual(prepared.runner_request['launch_sha256'], digest(launch))
        self.assertEqual(prepared.evaluation.evaluator_profile_sha256, self.profile.fingerprint())
        self.assertEqual(prepared.role_policy_sha256, self.profile.role_policy_sha256)
        self.assertEqual((prepared.reviewer_uid, prepared.guard_sha256, prepared.dropper_sha256,
                          prepared.runtime_sha256),
                         (self.profile.reviewer_uid, self.profile.guard_sha256,
                          self.profile.dropper_sha256, self.profile.runtime_sha256))

    def test_source_listing_uses_fixed_clean_environment_without_timeout(self):
        target = Path(self.tmp.name) / 'projection'
        with patch.object(pool_launch.subprocess, 'run', return_value=Mock(stdout=b'approved.py\0')) as run:
            pool_launch._copy_source(self.source, target)
        self.assertEqual((target / 'approved.py').read_text(), 'answer = 42\n')
        args, kwargs = run.call_args
        self.assertEqual(args[0], ['/usr/bin/git', '--no-optional-locks', '-C', str(self.source),
                                   'ls-files', '-z'])
        self.assertEqual(kwargs['env'], pool_launch._GIT_ENV)
        self.assertEqual(kwargs['env']['GIT_CONFIG_GLOBAL'], '/dev/null')
        self.assertEqual(kwargs['env']['GIT_CONFIG_NOSYSTEM'], '1')
        self.assertNotIn('timeout', kwargs)
        self.assertEqual(kwargs['stdin'], subprocess.DEVNULL)

    def native_inputs(self):
        signal = self.preparation.signal
        prompt = 'Review this sealed fixture, and return the full report.'
        subprocess.run(['git', '-C', str(self.source), '-c', 'user.name=Fixture',
                        '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'candidate'], check=True)
        candidate = subprocess.check_output(['git', '-C', str(self.source), 'rev-parse', 'HEAD'], text=True).strip()
        issue = signal.fence.scope.key.issue_id
        stage = NativeStage(issue, 'UIF-1', 'independent-review', 'review',
                            signal.run, 0, signal.scope_sha256, 'plan', self.source)
        checkpoint = wire({'issue':stage.issue_identifier, 'issue_id':issue, 'run':signal.run,
                           'state':stage.stage, 'scope_sha256':stage.scope_sha256, 'candidate':candidate})
        author = wire({'issue_id':issue, 'identifier':stage.issue_identifier, 'run':signal.run,
                       'scope_sha256':stage.scope_sha256, 'state':'investigate', 'kind':'worker',
                       'phase':'complete', 'target':stage.stage, 'report_posted':True, 'session_id':'author',
                       'report':{'routing':{'issue':stage.issue_identifier, 'state':'investigate', 'run':signal.run}}})
        authority, comments = b'{"role":"review"}', b'[]'
        request = GuardedNativeReviewRequest(
            TurnKey(issue, stage.stage, signal.run, 0, '1'*32, 'codex', self.profile.model),
            stage.scope_sha256, *(sha256(raw).hexdigest() for raw in (checkpoint, author, authority, comments)),
            candidate, 'author',
            self.profile.fingerprint(), '8'*64, sha256(prompt.encode()).hexdigest(),
        )
        call = ModelCall(request.turn, stage, '', None, None, AsyncMock())
        reservation = NativeReviewReservation(stage, None, checkpoint, comments, authority, author,
                                              '9'*64, AsyncMock())
        return {'call':call, 'reservation':reservation, 'request':request, 'prompt':prompt}

    def test_native_report_seals_exact_prompt_candidate_and_request(self):
        root = Path(self.tmp.name) / 'native-roles'
        binding = {'mode':'native-review-read-only','write_roots':[],'read_roots':['/review'],
                   'source_sha256':self.preparation.source_sha256}
        inputs = self.native_inputs()
        request, prompt = inputs['request'], inputs['prompt']
        prepare = bind_native_report_launch(profile=self.profile, allow_review=True, root=root)
        def launch_native(candidate_request, candidate_prompt):
            return asyncio.run(prepare(self.preparation, 'lease', binding,
                                       **(inputs | {'request':candidate_request, 'prompt':candidate_prompt})))

        with self.assertRaisesRegex(Hold, 'launch_native'):
            launch_native(request, 'Changed prompt')
        for changed in (replace(request, scope_sha256='f'*64), replace(request, candidate='f'*40),
                        replace(request, turn=replace(request.turn, attempt=2))):
            with self.subTest(changed=changed), self.assertRaisesRegex(Hold, 'launch_native'):
                launch_native(changed, prompt)
        self.assertFalse(root.exists())
        approved = self.source / 'approved.py'
        before = approved.read_bytes()
        approved.write_bytes(b'changed after seal\n')
        with self.assertRaisesRegex(Hold, 'candidate_projection'):
            launch_native(request, prompt)
        self.assertFalse(list(root.iterdir()))
        approved.write_bytes(before)
        prepared = launch_native(request, prompt)
        directory = root / prepared.runner_request['slot']
        work = decode((directory / 'request.json').read_bytes())
        launch = decode((directory / 'launch.json').read_bytes())
        self.assertEqual(work['prompt'], prompt)
        self.assertEqual(work['ordinary_review']['native_review'],
                         {'request_sha256':digest(asdict(request)), 'candidate':request.candidate})
        self.assertEqual(launch['request_sha256'], digest(work))
        with self.assertRaisesRegex(Hold, 'launch_changed'):
            bind_pool_review_launch(profile=self.profile, allow_review=True, root=root)(
                self.preparation, 'lease', binding,
            )

    def test_nested_projection_directories_remain_private_under_production_umask(self):
        nested = self.source / 'nested' / 'source'
        nested.mkdir(parents=True)
        (nested / 'approved.py').write_text('nested = True\n')
        subprocess.run(['git', '-C', str(self.source), 'add', 'nested/source/approved.py'], check=True)

        target = Path(self.tmp.name) / 'projection'
        prior_umask = os.umask(0o007)
        try:
            pool_launch._copy_source(self.source, target)
        finally:
            os.umask(prior_umask)

        self.assertEqual((target / 'nested' / 'source' / 'approved.py').read_text(), 'nested = True\n')
        for directory in (target, target / 'nested', target / 'nested' / 'source'):
            self.assertEqual(stat.S_IMODE(directory.stat().st_mode), 0o700)

    def test_failed_local_git_listing_stays_held_without_projection(self):
        target = Path(self.tmp.name) / 'projection'
        with patch.object(pool_launch.subprocess, 'run',
                          side_effect=subprocess.CalledProcessError(1, '/usr/bin/git')):
            with self.assertRaisesRegex(Hold, 'ordinary_pool_review_launch_source'):
                pool_launch._copy_source(self.source, target)
        self.assertFalse(target.exists())
        self.assertFalse(target.with_name('.' + target.name + '.stage').exists())

    def test_false_policy_cannot_prepare_a_slot(self):
        with self.assertRaisesRegex(Hold, 'policy'):
            bind_pool_review_launch(profile=self.profile,
                allow_review=False, root=Path(self.tmp.name) / 'roles')(self.preparation, 'pool-lease', {})

    def test_effective_broker_reads_the_written_launch_and_live_pool_fence(self):
        self._check_effective_broker()

    def test_effective_broker_reads_exact_native_report_mode_and_fence(self):
        self._check_effective_broker(native=True)

    def _check_effective_broker(self, *, native=False):
        fixture = os.environ.get('UIF_EFFECTIVE_TYPED_REVIEW_BROKER_FIXTURE')
        if fixture is None:
            self.skipTest('Requires the separately retained effective Foo broker')
        tools = Path(__file__).resolve().parents[2] / 'tools/delivery'
        sys.path.insert(0, str(tools))
        self.addCleanup(sys.path.remove, str(tools))
        from transform_ordinary_review_broker import render_broker
        if native:
            from render_ordinary_typed_review_helper import flatten_stream_child

            leaf = 'uif.ordinary_guarded_stock_child'
            child = ModuleType(leaf)
            child.__package__ = 'uif'
            source = tools.parent.parent / 'src/uif/stokowski_cloudflare/ordinary_guarded_stock_child.py'
            exec(compile(flatten_stream_child(source.read_bytes()), str(source), 'exec'), child.__dict__)
            self.enterContext(patch.dict(sys.modules, {leaf: child}))

        root = Path(self.tmp.name) / 'roles'
        broker_path = root.parent / 'rendered_broker.py'
        broker_path.write_bytes(render_broker(Path(fixture).read_bytes()))
        spec = importlib.util.spec_from_file_location('integration_broker', broker_path)
        broker = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = broker
        self.addCleanup(sys.modules.pop, spec.name)
        spec.loader.exec_module(broker)

        resources = {'cpu_millis': 100, 'memory_bytes': 1000}
        binding = {'mode': 'native-review-read-only', 'write_roots': [],
                   'read_roots': [str(self.source)], 'source_sha256': self.preparation.source_sha256,
                   'resources': resources}
        if native:
            native_inputs = self.native_inputs()
            prepared = asyncio.run(bind_native_report_launch(profile=self.profile,
                allow_review=True, root=root)(self.preparation, 'pool-lease', binding, **native_inputs))
        else:
            prepared = bind_pool_review_launch(profile=self.profile,
                allow_review=True, root=root)(self.preparation, 'pool-lease', binding)
        directory = root / prepared.runner_request['slot']
        request = broker._request(directory, os.getuid())
        self.assertEqual(request.digest, prepared.runner_request['launch_sha256'])
        self.assertEqual(request.projection_sha256, broker.projection_digest(directory / 'projection',
                         custody_root=root))

        operation_root = root / 'operations'
        operation_root.mkdir(mode=0o700)
        pool = root / 'pool'
        pool.mkdir(mode=0o700)
        database = pool / 'state.sqlite'
        connection = sqlite3.connect(database)
        try:
            connection.execute('CREATE TABLE leases (id TEXT, fingerprint TEXT, status TEXT)')
            connection.execute('INSERT INTO leases VALUES (?, ?, ?)', ('pool-lease', digest(binding), 'running'))
            connection.commit()
        finally:
            connection.close()
        database.chmod(0o600)
        cfg = {'controller_uid': os.getuid(), 'operation_locks': str(operation_root),
               'pool_database': str(database), 'ordinary_review': {
                   'profile_sha256': self.profile.fingerprint(),
                   'role_policy_sha256': self.profile.role_policy_sha256}}
        lock = operation_root / (self.request.original_id + '.lock')
        fd = os.open(lock, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            work, effective_resources = broker._check_original(cfg, directory, request)
            self.assertEqual(work['ordinary_review']['evaluation_sha256'], digest(asdict(self.request)))
            self.assertEqual(effective_resources, resources)
            if native:
                self.assertEqual(work['ordinary_review']['native_review'], {
                    'request_sha256':digest(asdict(native_inputs['request'])),
                    'candidate':native_inputs['request'].candidate,
                })
        finally:
            os.close(fd)
        with self.assertRaisesRegex(broker.LaunchHold, 'fence_not_held'):
            broker._check_original(cfg, directory, request)
