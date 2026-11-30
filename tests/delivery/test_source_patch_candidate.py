"""Source-only stock Codex author fixture; no executable provider or publisher."""
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from uif.effect_authority import SourcePin
from uif.handoff_store import Hold
from uif.stokowski_cloudflare.native_composition import observe_clean_assignment_workspace
from uif.stokowski_cloudflare.source_patch_candidate import source_patch_approval, stage_source_patch

from test_native_remote_authority import FENCE, ISSUE


class SourcePatchCandidateTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name).resolve()
        self.git('init', '-b', 'candidate')
        self.git('config', 'user.email', 'offline@example.invalid')
        self.git('config', 'user.name', 'Offline fixture')
        self.git('remote', 'add', 'origin', 'https://github.com/maldous/offmenu.git')
        for name in ('safe.txt', 'other.txt'):
            (self.path / name).write_text('before\n')
        self.git('add', '--', 'safe.txt', 'other.txt')
        self.git('commit', '-m', 'base')
        head = self.git('rev-parse', 'HEAD').strip().decode()
        tree = self.git('rev-parse', 'HEAD^{tree}').strip().decode()
        self.fence = replace(FENCE, source=SourcePin('maldous/offmenu', 'candidate', head, head, tree))
        self.checkout = observe_clean_assignment_workspace(
            self.path, self.fence.source, sha256((self.path / '.git/config').read_bytes()).hexdigest())
        self.patch = self.diff('safe.txt')
        self.inputs = dict(workspace=self.path, expected_checkout=self.checkout, fence=self.fence,
                           issue_id=ISSUE, scope_sha256='4' * 64, paths=('safe.txt',), patch=self.patch)
        self.approved = source_patch_approval(
            **{k: v for k, v in self.inputs.items() if k not in {'workspace', 'expected_checkout'}},
            checkout=self.checkout)

    def git(self, *args):
        return subprocess.check_output(['git', '-C', str(self.path), *args],
                                       stderr=subprocess.DEVNULL)

    def diff(self, name):
        path = self.path / name
        path.write_text('after\n')
        result = self.git('diff', '--', name)
        path.write_text('before\n')
        return result

    def stage(self, *, mode='code-author', verifier=None, **override):
        args = dict(self.inputs, **override)
        if verifier is None:
            verifier = lambda receipt: receipt == self.approved
        return stage_source_patch(mode=mode, verify_owner_approval=verifier, **args)

    def check_rejected(self, error, **kwargs):
        with self.assertRaisesRegex(Hold, error):
            self.stage(**kwargs)
        self.assertEqual(list((self.path / '.git').glob('uif-patch-candidate-*')), [])

    def test_candidate_tree_does_not_change_checkout_or_ordinary_index(self):
        old_index = (self.path / '.git/index').read_bytes()
        result = self.stage()
        self.assertEqual(self.git('show', result.candidate_tree + ':safe.txt'), b'after\n')
        self.assertEqual(self.git('show', result.candidate_tree + ':other.txt'), b'before\n')
        self.assertEqual((self.path / 'safe.txt').read_bytes(), b'before\n')
        self.assertEqual((self.path / '.git/index').read_bytes(), old_index)
        self.assertEqual(result.index_sha256, sha256(result.index_path.read_bytes()).hexdigest())
        self.assertEqual(result.approval_sha256, sha256(self.approved).hexdigest())

    def test_read_only_and_missing_or_stale_authority_leave_no_candidate(self):
        self.check_rejected('not_enabled', mode='read-only')
        self.check_rejected('approval', verifier=lambda receipt: False)
        self.check_rejected('approval', fence=replace(self.fence, generation=2))
        readings = iter((True, False))
        self.check_rejected('approval_changed', verifier=lambda receipt: next(readings))

    def test_patch_digest_and_manifest_prevent_scope_expansion(self):
        self.check_rejected('approval', patch=self.diff('other.txt'))
        self.check_rejected('patch_scope', patch=self.diff('other.txt'), verifier=lambda receipt: True)
        for name in ('../secret.txt', '.git/config', '.stokowski/settlement.json', 'private/foo'):
            self.check_rejected('paths', paths=(name,), verifier=lambda receipt: True)

    def test_source_drift_prevents_staging(self):
        (self.path / 'safe.txt').write_text('drift\n')
        self.git('add', '--', 'safe.txt')
        self.git('commit', '-m', 'drift')
        self.check_rejected('source_changed')

    def test_mode_change_refused(self):
        first, rest = self.patch.split(b'\n', 1)
        old_index, rest = rest.split(b'\n', 1)
        self.assertTrue(old_index.endswith(b' 100644'))
        patch = first + b'\nold mode 100644\nnew mode 100755\n' + old_index[:-7] + b'\n' + rest
        self.check_rejected('non_regular_or_mode_change', patch=patch, verifier=lambda receipt: True)

    def test_same_author_approval_does_not_stage_twice(self):
        result = self.stage()
        with self.assertRaisesRegex(Hold, 'already_retained'):
            self.stage()
        self.assertEqual(result.index_sha256, sha256(result.index_path.read_bytes()).hexdigest())

    def test_active_git_hook_is_refused_without_execution(self):
        marker = self.path.parent / (self.path.name + '.hook-executed')
        hook = self.path / '.git/hooks/post-index-change'
        hook.write_text(f'#!/bin/sh\ntouch {marker}\n')
        hook.chmod(0o755)
        self.check_rejected('private_git_hooks')
        self.assertFalse(marker.exists())
