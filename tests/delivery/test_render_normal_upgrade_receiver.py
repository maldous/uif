from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).parents[2] / 'tools/delivery'))
import commit_commissioned_normal_upgrade as u
import render_normal_upgrade_receiver as renderer
import test_render_normal_install_receiver as first_fixture


def pin(raw):
    return sha256(raw).hexdigest()


DRIVER = first_fixture.DRIVER.replace(
    'Path("/var/lib/uif-stokowski/idle-upgrade/normal-install-v1")',
    'Path("/var/lib/uif-stokowski/idle-upgrade/normal-upgrades-v1") / scope["OPERATION_ID"]').replace(
    'modules["install_commissioned_normal_selection"]', 'modules["install_commissioned_normal_upgrade"]')
start, remaining = DRIVER.split('def expect_handoff(resolve):', 1)
_, end = remaining.split('load_exact_sources =', 1)
DRIVER = start + '''def expect_handoff(resolve):
    original, archive, selector, dropin, prior, prior_archive, prior_selector, prior_dropin = resolve()
    assert original.operation_id == "d" * 64
    assert archive == b"new detached archive" and prior_archive == b"prior detached archive"
    assert len(selector) > 100 and len(dropin) > 100 and len(prior) > 100
    assert len(prior_selector) > 100 and len(prior_dropin) > 100
    handed_off.append((repr(original), archive, selector, dropin, prior, prior_archive, prior_selector, prior_dropin))
    return {"status": "fixture_handoff"}


load_exact_sources =''' + end
DRIVER = DRIVER.replace('return (0, 0, 0)', 'return (1, 1, 1) if case == "nonroot" else (0, 0, 0)')
DRIVER = DRIVER.replace('assert main() == {"status": "fixture_handoff"} and handed_off',
    'assert main() == {"status": "fixture_handoff"} and handed_off\n'
    '    assert main() == {"status": "fixture_handoff"} and handed_off[0] == handed_off[1]')


class RenderNormalUpgradeReceiver(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        delivery = Path(__file__).parents[2] / 'tools/delivery'
        self.sources = {name:(delivery/(name+'.py')).read_bytes() for name in renderer.SOURCE_MODULES}
        old_stage = str(u.guard.STAGES / 'uif1313-normal-old')
        new_stage = str(u.guard.STAGES / 'uif1313-normal-new')
        old_archive, new_archive = b'prior detached archive', b'new detached archive'
        old_dropin, new_dropin = map(u.normal.render_normal_dropin, (old_stage, new_stage))
        args = dict(source_head='1'*40, source_tree='2'*40, launcher_sha256='3'*64,
                    interpreter_sha256='4'*64, authority_config_sha256='5'*64)
        old_selector = u.normal.render_normal_selection(old_stage, release_sha256='6'*64, **args)
        new_selector = u.normal.render_normal_selection(new_stage, release_sha256='7'*64, **args)
        old_staged = u.NormalRuntimeStageApproval('b'*64, 'uif1313-normal-old', pin(old_archive),
            '6'*64, pin(u.guard.selector_dropin()), '8'*64)
        old_effective = u.effective.NormalEffectiveOriginal(old_stage, pin(old_dropin), pin(old_dropin), 0, 0, (), ())
        previous = u.first.SelectionOriginal('a'*64, old_staged, None, None,
            pin(u.guard.selector_dropin()), pin(old_selector), pin(old_dropin), old_effective)
        prior_raw = u.first.encode_selection_original(previous)
        new_staged = u.NormalRuntimeStageApproval('c'*64, 'uif1313-normal-new', pin(new_archive),
            '7'*64, pin(old_dropin), pin(old_selector))
        new_effective = replace(old_effective, stage=new_stage, expected_dropin_sha256=pin(new_dropin),
                                observed_disk_dropin_sha256=pin(new_dropin))
        self.original = u.UpgradeOriginal('d'*64, pin(prior_raw), pin(old_selector), pin(old_dropin),
            new_staged, pin(new_selector), pin(new_dropin), old_effective, new_effective)
        self.raw = u.encode_upgrade_original(self.original)
        self.artifacts = {'upgrade-original.json':self.raw, 'prior-selection-original.json':prior_raw,
            'bundle.tar':new_archive, 'selection.json':new_selector, u.normal.DROPIN:new_dropin,
            'prior-bundle.tar':old_archive, 'prior-selection.json':old_selector, 'prior-'+u.normal.DROPIN:old_dropin}
        self.receiver = self.root/'private_windmill_normal_upgrade_receiver.py'
        self.receiver.write_bytes(renderer.render_normal_upgrade_receiver(self.sources, pin(self.raw), 'd'*64))
        for name, raw in {**self.artifacts, **{k+'.py':v for k,v in self.sources.items()}}.items():
            (self.root/name).write_bytes(raw)

    def run_fixture(self, case):
        result = subprocess.run([sys.executable, '-I','-S','-B','-c',DRIVER,str(self.receiver),case],
            cwd=self.root, capture_output=True, text=True, timeout=15, check=True)
        return json.loads(result.stdout) if result.stdout else None

    def test_deterministic_exact_source_inputs_and_same_original_replay(self):
        self.assertEqual(renderer.render_normal_upgrade_receiver(dict(reversed(list(self.sources.items()))),
                         pin(self.raw), 'd'*64), self.receiver.read_bytes())
        self.assertIsNone(self.run_fixture('valid'))
        for sources, raw_pin, operation in (({}, pin(self.raw), 'd'*64), (self.sources, 'bad', 'd'*64),
                                             (self.sources, pin(self.raw), '../escape')):
            with self.assertRaises(ValueError): renderer.render_normal_upgrade_receiver(sources, raw_pin, operation)

    def test_every_artifact_and_sibling_is_checked_before_owner_handoff(self):
        for name in (*self.artifacts, *(module+'.py' for module in renderer.SOURCE_MODULES)):
            with self.subTest(name=name):
                leaf = self.root/name
                raw = leaf.read_bytes()
                leaf.write_bytes(raw + b'changed')
                result = self.run_fixture('changed')
                self.assertFalse(result['handed_off'])
                if name.endswith('.py') or name == 'upgrade-original.json': self.assertFalse(result['loaded'])
                leaf.write_bytes(raw)

    def test_missing_or_symlinked_original_cannot_self_supply_expected_pin(self):
        leaf = self.root/'prior-selection-original.json'
        raw = leaf.read_bytes()
        leaf.unlink()
        self.assertFalse(self.run_fixture('missing')['handed_off'])
        outside = self.root/'other'
        outside.write_bytes(raw)
        leaf.symlink_to(outside)
        self.assertFalse(self.run_fixture('symlink')['handed_off'])

    def test_wrong_operation_or_independent_pin_refused(self):
        for expected, operation in ((pin(self.raw), 'e'*64), ('f'*64, 'd'*64)):
            self.receiver.write_bytes(renderer.render_normal_upgrade_receiver(self.sources, expected, operation))
            self.assertFalse(self.run_fixture('wrong original')['handed_off'])

    def test_arguments_nonisolated_entry_and_ambient_imports_refused(self):
        for case in ('args', 'nonroot'):
            result = self.run_fixture(case)
            self.assertFalse(result['opened'])
        for module in ('contextlib','hashlib','sitecustomize'):
            (self.root/(module+'.py')).write_text('raise RuntimeError("ambient import ran")\n')
        result = subprocess.run([sys.executable, '-S','-B',str(self.receiver)],
            cwd=self.root, env={**os.environ, 'PYTHONPATH':str(self.root)}, capture_output=True,text=True,timeout=15)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('-I -S -B',result.stderr)
        self.assertNotIn('ambient import ran', result.stderr)
        self.assertIsNone(self.run_fixture('valid'))


if __name__ == '__main__':
    unittest.main()
