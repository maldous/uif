"""Exact, detached protected workflow package CLI; no host or provider access."""
from contextlib import redirect_stderr
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import stat
import sys
from tempfile import TemporaryDirectory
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

    def test_enabled_projects_are_exactly_the_reviewed_set(self):
        self.value['enabled'] = ['UIF']
        output = self.dir / 'only'
        self.cli(output, self.write_manifest())
        rows = json.loads((output / forward.WORKFLOW_MEMBER).read_bytes())['projects']
        self.assertEqual({row['name'] for row in rows if not row['paused']}, {'UIF'})
        self.assertIn(b"('UIF',)", (output / 'launch.py').read_bytes())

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
