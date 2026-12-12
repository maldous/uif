"""Exact, detached protected workflow package CLI; no host or provider access."""
import asyncio
from contextlib import nullcontext, redirect_stderr
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import stat
import sys
from tempfile import TemporaryDirectory
from textwrap import dedent
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

import test_commissioned_normal_service as normal
import test_protected_polling_workflow as workflow

forward = normal.forward


def digest(raw):
    return sha256(raw).hexdigest()


class ForwardPollingPackageCLITest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.dir = Path(temporary.name)
        self.prior = normal.CommissionedServiceTest().build(
            (forward.PRIOR_HEAD, forward.PRIOR_TREE), stage=forward.PRIOR_STAGE,
            pins=[forward.PRIOR_ADAPTER, *normal.PINS[1:]])
        # The generic startup fixture omits its final normal native dispatch.
        # Add the exact existing native-entry statement to test the CLI binder.
        needle = b'    _NativeSinks(orchestrator, _RemoteComposition)\n'
        self.assertEqual(self.prior.count(needle), 1)
        self.prior = self.prior.replace(needle, needle +
            b'    runpy.run_module("stokowski",run_name="__main__")\n')
        self.prior_path = self.dir / 'accepted-launch.py'
        self.prior_path.write_bytes(self.prior)
        self.manifest = self.dir / 'polling-inputs.json'
        self.owner = 'd'*64
        baseline, roster = workflow.inputs()
        inputs = {'baseline.json':workflow.raw(baseline), 'roster.json':workflow.raw(roster),
                  'ledger.py':workflow.LEDGER_SOURCE, **workflow.PROMPTS}
        for name, raw in inputs.items():
            path = self.dir / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(raw)
        self.value = {'schema':forward.POLLING_SCHEMA, 'stage':workflow.STAGE,
                      'enabled':['OffMenu', 'UIF'], 'ledger_path':workflow.LEDGER,
                      'baseline_sha256':digest(inputs['baseline.json']),
                      'roster_sha256':digest(inputs['roster.json']),
                      'ledger_source_sha256':digest(inputs['ledger.py']),
                      'prompts':{name:digest(raw) for name, raw in workflow.PROMPTS.items()}}
        self.options = self.write_manifest()

    def write_manifest(self):
        raw = workflow.raw(self.value)
        self.manifest.write_bytes(raw)
        return ['--polling-inputs', str(self.manifest), '--polling-inputs-sha256', digest(raw)]

    def cli(self, output, opts=()):
        with patch.object(forward, 'PREIMAGE', digest(self.prior)), patch.object(sys, 'argv', [
            'compose_forward_normal_launch.py', str(self.prior_path), workflow.STAGE, *normal.PINS,
            str(output), '--commissioned-source', normal.HEAD, normal.TREE,
            '--managed-codex-pin', self.owner, *opts,
        ]):
            forward.main()

    def test_legacy_output_is_the_exact_existing_launcher(self):
        output = self.dir / 'legacy.py'
        self.cli(output)
        with patch.object(forward, 'PREIMAGE', digest(self.prior)):
            before = forward.compose(self.prior, workflow.STAGE, normal.PINS,
                commissioned_source=(normal.HEAD, normal.TREE), managed_codex_pin=self.owner)
        self.assertEqual(output.read_bytes(), before)

    def test_repeated_fragments_bind_full_roster_and_all_exact_bytes(self):
        def package(path):
            return {str(member.relative_to(path)):(member.read_bytes(), stat.S_IMODE(member.stat().st_mode))
                    for member in path.rglob('*') if member.is_file()}
        one, two = self.dir / 'one', self.dir / 'two'
        self.cli(one, self.options)
        self.cli(two, self.options)
        first = package(one)
        self.assertEqual(first, package(two))
        self.assertEqual(first.keys(), {'launch.py', forward.LEDGER_MEMBER, forward.WORKFLOW_MEMBER,
                                        *('workflow/'+path for path in workflow.PROMPTS)})
        self.assertTrue(all(mode == 0o444 for _, mode in first.values()))
        roster = json.loads(first[forward.WORKFLOW_MEMBER][0])['projects']
        self.assertEqual({row['name']:row['paused'] for row in roster},
                         {'OffMenu':False, 'UIF':False, 'NewProject':True})
        launcher = first['launch.py'][0]
        for name in first.keys() - {'launch.py'}:
            self.assertIn(digest(first[name][0]).encode(), launcher)
        self.assertIn(workflow.LEDGER.encode(), launcher)
        self.assertIn(b"('OffMenu', 'UIF')", launcher)
        with self.assertRaises(FileExistsError):
            self.cli(one, self.options)
        self.assertEqual(first, package(one))

    def test_standing_ports_are_pinned_and_passed_into_the_actual_native_calls(self):
        module = b"""def build_ports(*, unit, stage):
    async def admit(hint):
        return None
    def complete(signal):
        return None
    return admit, complete
"""
        path = self.dir / 'reviewed-client.py'
        path.write_bytes(module)
        opts = [*self.options, '--ordinary-owner-ports', str(path),
                '--ordinary-owner-ports-sha256', digest(module)]
        package = self.dir / 'bound'
        self.cli(package, opts)
        member = package / forward.ORDINARY_PORTS_MEMBER
        self.assertEqual(member.read_bytes(), module)
        self.assertEqual(stat.S_IMODE(member.stat().st_mode), 0o444)
        raw = (package / 'launch.py').read_bytes()
        self.assertIn(digest(module).encode(), raw)
        self.assertIn(b'ordinary_owner_admission=_ordinary_admit', raw)
        self.assertIn(b'ordinary_completion_signal=_ordinary_complete', raw)
        self.assertLess(raw.index(b'def _BuildOrdinaryPorts'), raw.index(b'guarded_staged_entry(**_StartupArgs)'))
        path.write_bytes(module + b'# changed')
        with self.assertRaisesRegex(ValueError, 'digest differs'):
            self.cli(self.dir / 'unreviewed', opts)
        self.assertFalse((self.dir / 'unreviewed').exists())

    def test_rendered_port_loader_rejects_changed_bytes_before_execution(self):
        module = b"""def build_ports(*, unit, stage):
    async def admit(hint):
        return (unit, stage, hint)
    def complete(signal):
        return (unit, stage, signal)
    return admit, complete
"""
        path = self.dir / 'reviewed-client.py'
        path.write_bytes(module)
        package = self.dir / 'loader'
        self.cli(package, [*self.options, '--ordinary-owner-ports', str(path),
                           '--ordinary-owner-ports-sha256', digest(module)])
        launch = (package / 'launch.py').read_text()
        loader = dedent(launch[launch.index('    def _BuildOrdinaryPorts'):launch.index(
            '    guarded_staged_entry(**_StartupArgs)')])
        modules = {}
        read = []
        def read_pinned(request, limit):
            read.append((request, limit))
            return path.read_bytes()
        env = {'_GuardedPath':Path, '_CRaw':read_pinned,
               '_StartupHash':SimpleNamespace(sha256=sha256), '_StartupModule':ModuleType,
               '_StartupSys':SimpleNamespace(modules=modules, stderr=StringIO()),
               '_GuardedStartUnit':'fixture.service'}
        exec(loader, env)
        admit, complete = env['_BuildOrdinaryPorts']()
        self.assertTrue(callable(admit))
        self.assertEqual(complete('sample'), ('fixture.service', Path(workflow.STAGE).name, 'sample'))
        self.assertEqual(read, [(Path(workflow.STAGE) / forward.ORDINARY_PORTS_MEMBER, 4*1024*1024)])
        modules.clear()
        path.write_bytes(b'raise AssertionError("untrusted bytes executed")')
        with self.assertRaises(SystemExit) as raised:
            env['_BuildOrdinaryPorts']()
        self.assertEqual(raised.exception.code, 78)
        self.assertFalse(modules)

    def test_role_client_member_is_consumed_by_exact_detached_launcher(self):
        from uif.stokowski_cloudflare.ordinary_owner_runtime import render_native_client_member
        from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint

        binding = '7'*64
        unit, stage = 'fixture.service', Path(workflow.STAGE).name
        owner_bytes = render_native_client_member(unit=unit, stage=stage, release_binding_sha256=binding,
            admission=OwnerEndpoint(Path('/run/fixture/admission.sock'), 0),
            completion=OwnerEndpoint(Path('/run/fixture/completion.sock'), 0))
        member = self.dir / 'generated-client.py'
        member.write_bytes(owner_bytes)
        package = self.dir / 'real-ports'
        self.cli(package, [*self.options, '--ordinary-owner-ports', str(member),
                           '--ordinary-owner-ports-sha256', digest(owner_bytes)])
        raw = (package / 'launch.py').read_text()
        loader = dedent(raw[raw.index('    def _BuildOrdinaryPorts'):raw.index(
            '    guarded_staged_entry(**_StartupArgs)')])
        env = {'_GuardedPath':Path, '_CRaw':lambda _p,_l: (package / forward.ORDINARY_PORTS_MEMBER).read_bytes(),
               '_StartupHash':SimpleNamespace(sha256=sha256), '_StartupModule':ModuleType,
               '_StartupSys':SimpleNamespace(modules={}, stderr=StringIO()), '_GuardedStartUnit':unit}
        exec(loader, env)
        with patch('uif.stokowski_cloudflare.ordinary_owner_transport.native_owner_ports',
                   wraps=__import__('uif.stokowski_cloudflare.ordinary_owner_transport',
                                    fromlist=['native_owner_ports']).native_owner_ports) as client:
            admission, completion = env['_BuildOrdinaryPorts']()
            self.assertTrue(callable(admission) and callable(completion))
            self.assertEqual(client.call_args.kwargs['release_sha256'], binding)
            env['_GuardedStartUnit']='foreign.service'
            with self.assertRaises(SystemExit):
                env['_BuildOrdinaryPorts']()
            self.assertEqual(client.call_count, 1)

    def test_detached_launcher_loads_opt_in_fresh_selection_from_pinned_member(self):
        from uif.stokowski_cloudflare.ordinary_owner_runtime import render_native_client_member
        from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
        from uif.stokowski_foo_issue_selection import FooFreshIssueSelection

        unit, stage = 'fixture.service', Path(workflow.STAGE).name
        selection = FooFreshIssueSelection('UIF', ('Awaiting change',))
        owner_bytes = render_native_client_member(unit=unit, stage=stage,
            release_binding_sha256='4' * 64,
            admission=OwnerEndpoint(Path('/run/fixture/admission.sock'), 0),
            completion=OwnerEndpoint(Path('/run/fixture/completion.sock'), 0),
            fresh_issue_selection=selection)
        member = self.dir / 'dynamic-client.py'
        member.write_bytes(owner_bytes)
        package = self.dir / 'dynamic-ports'
        self.cli(package, [*self.options, '--ordinary-owner-ports', str(member),
                           '--ordinary-owner-ports-sha256', digest(owner_bytes)])
        raw = (package / 'launch.py').read_text()
        self.assertIn('"fresh_issue_selection": _fresh_issue_selection', raw)
        loader = dedent(raw[raw.index('    def _BuildOrdinaryPorts'):raw.index(
            '    guarded_staged_entry(**_StartupArgs)')])
        env = {'_GuardedPath':Path, '_CRaw':lambda _p,_l: owner_bytes,
               '_StartupHash':SimpleNamespace(sha256=sha256), '_StartupModule':ModuleType,
               '_StartupSys':SimpleNamespace(modules={}, stderr=StringIO()), '_GuardedStartUnit':unit}
        exec(loader, env)
        admit, complete, mounted = env['_BuildOrdinaryPorts'](include_selection=True)
        self.assertTrue(callable(admit) and callable(complete))
        self.assertEqual(mounted, selection)

    def test_selected_native_wrapper_registers_after_conductor_initial_load_once(self):
        """The real normal owner start remains the sole initial workflow load."""
        prefix = '''async def _native_owner_start(owner):
    errors = owner._load_workflow()
    if errors:
        raise RuntimeError(errors)
    events.append(('native', owner.cfg.tracker.project_slug))
    return owner.cfg.tracker.project_slug

async def _bound_owner_start(owner):
        return await _native_owner_start(owner)

def boot():
        runpy.run_module("stokowski",run_name="__main__")
'''
        binding = {
            'schema': 'uif.selected-native-role/1',
            'manifest': '/etc/uif/ordinary-uif1348/native-role.json',
            'manifest_sha256': 'a' * 64,
            'site': '/etc/uif/ordinary-uif1348/native-site.py',
            'site_sha256': 'b' * 64,
            'recovery_interval': 30,
        }
        rendered = forward._bind_selected_native_role(prefix, binding)
        events = []

        class Owner:
            project_name = 'UIF'
            def __init__(self):
                self.workflow = None
            @property
            def cfg(self):
                self.assert_loaded()
                return self.workflow
            def assert_loaded(self):
                if self.workflow is None:
                    raise AssertionError('conductor cfg read before workflow load')
            def _load_workflow(self):
                events.append('load')
                self.workflow = SimpleNamespace(tracker=SimpleNamespace(project_slug='uif'))
                return []

        class Composition:
            @staticmethod
            def register_ordinary_native_owner(owner):
                events.append(('registered', owner.cfg.tracker.project_slug))

        scope = {'events': events, '_RemoteComposition': Composition,
                 'runpy': SimpleNamespace(), 'publication': object()}
        mount = patch('uif.stokowski_cloudflare.assess_observer_lifecycle.mount_native_assess_observers',
                      return_value=nullcontext())
        mounted = mount.start()
        self.addCleanup(mount.stop)
        exec(compile(rendered, 'selected-native-wrapper', 'exec'), scope)
        owner = Owner()
        self.assertEqual(asyncio.run(scope['_bound_owner_start'](owner)), 'uif')
        self.assertEqual(events, ['load', ('registered', 'uif'), ('native', 'uif')])
        self.assertIs(mounted.call_args.kwargs['owner'], owner)
        self.assertIs(mounted.call_args.kwargs['publication'], scope['publication'])
        self.assertIs(owner._load_workflow.__func__, Owner._load_workflow)

        class InvalidOwner(Owner):
            def _load_workflow(self):
                events.append('invalid-load')
                return ['invalid workflow']

        invalid = InvalidOwner()
        with self.assertRaisesRegex(RuntimeError, 'invalid workflow'):
            asyncio.run(scope['_bound_owner_start'](invalid))
        self.assertEqual(events[-1], 'invalid-load')
        self.assertIs(invalid._load_workflow.__func__, InvalidOwner._load_workflow)

    def test_standing_ports_cli_cannot_bypass_the_reviewed_polling_scope(self):
        target = self.dir / 'not-bound'
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            self.cli(target, ['--ordinary-owner-ports', 'irrelevant',
                              '--ordinary-owner-ports-sha256', '0'*64])
        self.assertFalse(target.exists())

    def test_enabled_projects_are_exactly_the_reviewed_set(self):
        self.value['enabled'] = ['UIF']
        output = self.dir / 'only'
        self.cli(output, self.write_manifest())
        rows = json.loads((output / forward.WORKFLOW_MEMBER).read_bytes())['projects']
        self.assertEqual({row['name'] for row in rows if not row['paused']}, {'UIF'})
        self.assertIn(b"('UIF',)", (output / 'launch.py').read_bytes())

    def test_reviewed_capacity_overrides_only_the_shared_agent_ceiling(self):
        baseline = self.dir / 'baseline'
        self.cli(baseline, self.options)
        previous = json.loads((baseline / forward.WORKFLOW_MEMBER).read_bytes())
        self.assertEqual(previous['agent']['max_concurrent_agents'], 6)
        self.value['max_concurrent_agents'] = 64
        output = self.dir / 'capacity'
        self.cli(output, self.write_manifest())
        updated = json.loads((output / forward.WORKFLOW_MEMBER).read_bytes())
        previous['agent']['max_concurrent_agents'] = 64
        self.assertEqual(previous, updated)
        for invalid in (True, None, -1, 65):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.value['max_concurrent_agents'] = invalid
                self.cli(self.dir / 'invalid-capacity', self.write_manifest())
        self.assertFalse((self.dir / 'invalid-capacity').exists())

    def test_reviewed_project_cap_changes_only_selected_project_and_launcher_pin(self):
        for member, pin in [('baseline.json', 'baseline_sha256'), ('roster.json', 'roster_sha256')]:
            path = self.dir / member
            data = json.loads(path.read_bytes())
            row = data['projects'][0] if member == 'baseline.json' else data['OffMenu']
            row['max_concurrent'] = 1
            path.write_bytes(workflow.raw(data))
            self.value[pin] = digest(path.read_bytes())
        self.value['max_concurrent_agents'] = 64
        original = self.dir / 'original'
        old_options = self.write_manifest()
        self.cli(original, old_options)
        before = json.loads((original / forward.WORKFLOW_MEMBER).read_bytes())
        self.assertEqual(before['projects'][0]['max_concurrent'], 1)
        self.value['project_caps'] = {'OffMenu': 64}
        options = self.write_manifest()
        with self.assertRaisesRegex(ValueError, 'digest differs'):
            self.cli(self.dir / 'stale', old_options)
        updated = self.dir / 'updated'
        self.cli(updated, options)
        raw = (updated / forward.WORKFLOW_MEMBER).read_bytes()
        before['projects'][0]['max_concurrent'] = 64
        self.assertEqual(json.loads(raw), before)
        self.assertIn(digest(raw).encode(), (updated / 'launch.py').read_bytes())

    def test_project_caps_require_enabled_names_and_the_reviewed_shared_ceiling(self):
        target = self.dir / 'invalid-caps'
        for caps in (None, [], {}, {'Unknown': 1}, {'NewProject': 1}, {'UIF': 7},
                     {'UIF': True}, {'UIF': 0}, {'UIF': -1}, {'UIF': '1'}, {'UIF': 2.5}):
            self.value['project_caps'] = caps
            with self.subTest(caps=caps), self.assertRaises(ValueError):
                self.cli(target, self.write_manifest())
            self.assertFalse(target.exists())

    def test_production_selection_path_is_not_a_detached_output(self):
        with self.assertRaisesRegex(ValueError, 'private detached output parent'):
            self.cli(workflow.STAGE, self.options)

    def test_tampered_or_incomplete_evidence_never_publishes(self):
        target = self.dir / 'invalid'
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            self.cli(target, self.options[:2])
        with self.assertRaisesRegex(ValueError, 'digest differs'):
            self.cli(target, [*self.options[:3], '0'*64])
        self.value['stage'] = '/opt/uif-stokowski/unapproved-target'
        with self.assertRaisesRegex(ValueError, 'invalid reviewed polling manifest'):
            self.cli(target, self.write_manifest())
        self.value['stage'] = workflow.STAGE
        self.value['enabled'] = []
        with self.assertRaisesRegex(ValueError, 'distinct protected native project names'):
            self.cli(target, self.write_manifest())
        self.value['enabled'] = ['OffMenu','UIF']
        self.value['prompts'].pop('prompts/read.md')
        with self.assertRaisesRegex(ValueError, 'incomplete exact prompt'):
            self.cli(target, self.write_manifest())
        self.value['prompts']['prompts/read.md'] = digest(workflow.PROMPTS['prompts/read.md'])
        self.dir.joinpath('ledger.py').write_bytes(b'tampered')
        with self.assertRaisesRegex(ValueError, 'digest differs'):
            self.cli(target, self.write_manifest())
        self.assertFalse(target.exists())

    def test_same_bytes_through_unreviewed_symlink_are_rejected(self):
        target = self.dir / 'invalid'
        path = self.dir / 'prompts/read.md'
        path.unlink()
        matching = self.dir / 'matching'
        matching.write_bytes(workflow.PROMPTS['prompts/read.md'])
        path.symlink_to(matching)
        with self.assertRaises(OSError):
            self.cli(target, self.options)
        self.assertFalse(target.exists())
