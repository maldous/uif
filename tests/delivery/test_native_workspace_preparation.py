from hashlib import sha256
from importlib.util import find_spec
import errno
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from uif.effect_authority import SourcePin
from uif.handoff_store import Hold
from uif.stokowski_cloudflare.native_workspace_preparation import (
    _copy_pinned_bundle, _git, place_prepared_workspace, prepare_detached_workspace,
)


class NativeWorkspacePreparationTest(unittest.TestCase):
    def test_bundle_materialization_is_private_create_only_and_source_pinned(self):
        with tempfile.TemporaryDirectory() as parent:
            root = Path(parent)
            origin = root / 'origin'
            origin.mkdir()
            _git(origin, 'init', '--template=', '-b', 'develop')
            (origin / 'file').write_text('exact\n')
            _git(origin, 'add', 'file')
            _git(origin, '-c', 'user.email=fixture@example.invalid', '-c', 'user.name=Fixture',
                 'commit', '-m', 'fixture')
            head, tree = [_git(origin, 'rev-parse', name).decode().strip()
                          for name in ('HEAD', 'HEAD^{tree}')]
            source = SourcePin('maldous/offmenu', 'develop', head, head, tree)
            bundle = root / 'origin.bundle'
            _git(origin, 'bundle', 'create', str(bundle), 'develop')
            pin = sha256(bundle.read_bytes()).hexdigest()
            stages = root / 'staging'
            stages.mkdir(mode=0o700)
            existing = stages / 'UIF-1'
            existing.mkdir()
            before = (origin / 'file').read_bytes()
            with self.assertRaisesRegex(Hold, 'bundle_digest'):
                prepare_detached_workspace(stages, bundle, 'a'*64, source)
            failed, = set(stages.iterdir()) - {existing}
            self.assertEqual((failed / '.uif-input.bundle').read_bytes(), bundle.read_bytes())
            self.assertFalse((failed / '.git').exists())
            alias = root / 'alias.bundle'
            alias.symlink_to(bundle)
            with self.assertRaises(OSError) as blocked:
                prepare_detached_workspace(stages, alias, pin, source)
            self.assertEqual(blocked.exception.errno, errno.ELOOP)
            oversized = root / 'oversized.bundle'
            with oversized.open('wb') as stream:
                stream.truncate((512 * 1024 * 1024) + 1)
            with self.assertRaisesRegex(Hold, 'bundle_type_or_size'):
                prepare_detached_workspace(stages, oversized, pin, source)
            fifo = root / 'fifo.bundle'
            os.mkfifo(fifo)
            with self.assertRaisesRegex(Hold, 'bundle_type_or_size'):
                prepare_detached_workspace(stages, fifo, pin, source)
            self.assertEqual(list(existing.iterdir()), [])
            first, observed = prepare_detached_workspace(stages, bundle, pin, source)
            second, other = prepare_detached_workspace(stages, bundle, pin, source)
            self.assertNotEqual(first, second)
            self.assertNotEqual(observed['inode'], other['inode'])
            self.assertEqual((first / 'file').read_bytes(), before)
            self.assertEqual((origin / 'file').read_bytes(), before)
            self.assertTrue(existing.is_dir())
            self.assertFalse((first / '.git/objects/info/alternates').exists())
            self.assertFalse((first / '.git/hooks').exists())
            with self.assertRaises(OSError) as collision:
                place_prepared_workspace(stages, first, 'UIF-1', source, observed)
            self.assertEqual(collision.exception.errno, errno.EEXIST)
            self.assertTrue(first.is_dir())
            self.assertEqual(list(existing.iterdir()), [])
            with self.assertRaisesRegex(Hold, 'observation'):
                place_prepared_workspace(stages, first, 'UIF-2', source, observed | {'inode': other['inode']})
            final = place_prepared_workspace(stages, first, 'UIF-2', source, observed)
            self.assertEqual(final, observed | {'path': str(stages / 'UIF-2')})
            self.assertFalse(first.exists())
            self.assertTrue(second.is_dir())
            self.assertEqual((stages / 'UIF-2/file').read_bytes(), before)

            # A lost sync acknowledgement must not replay the rename or undo
            # the exact target. In retained custody the owner can observe it.
            with patch('uif.stokowski_cloudflare.native_workspace_preparation.os.fsync',
                       side_effect=OSError(errno.EIO, 'uncertain sync')):
                with self.assertRaises(OSError) as lost:
                    place_prepared_workspace(stages, second, 'UIF-3', source, other)
            self.assertEqual(lost.exception.errno, errno.EIO)
            self.assertFalse(second.exists())
            target = stages / 'UIF-3'
            self.assertEqual((target / 'file').read_bytes(), before)
            with self.assertRaises(FileNotFoundError):
                place_prepared_workspace(stages, second, 'UIF-3', source, other)
            from uif.stokowski_cloudflare.native_composition import observe_clean_assignment_workspace
            self.assertEqual(observe_clean_assignment_workspace(target, source, other['git_config_sha256']),
                             other | {'path': str(target)})




    def test_input_descriptor_closed_if_stream_setup_fails(self):
        with tempfile.TemporaryDirectory() as parent:
            path = Path(parent) / 'input'
            path.write_bytes(b'input')
            opened = []
            original = os.open

            def track(*args, **kwargs):
                fd = original(*args, **kwargs)
                opened.append(fd)
                return fd

            with patch('uif.stokowski_cloudflare.native_workspace_preparation.os.open', side_effect=track):
                with patch('uif.stokowski_cloudflare.native_workspace_preparation.os.fdopen',
                           side_effect=OSError('stream setup failed')):
                    with self.assertRaisesRegex(OSError, 'stream setup failed'):
                        _copy_pinned_bundle(path, Path(parent) / 'copy', '0'*64)
            self.assertEqual(len(opened), 1)
            with self.assertRaises(OSError) as e:
                os.fstat(opened[0])
            self.assertEqual(e.exception.errno, errno.EBADF)

    @unittest.skipUnless(find_spec("stokowski"), "requires retained native Stokowski Core")
    def test_prepared_uif_source_supplies_real_core_checkpoint_baseline(self):
        from types import SimpleNamespace
        from stokowski import publication
        with tempfile.TemporaryDirectory() as parent:
            root=Path(parent);origin=root/'origin';origin.mkdir()
            _git(origin,'init','--template=','-b','develop')
            (origin/'file').write_text('base\n');_git(origin,'add','file')
            _git(origin,'-c','user.email=fixture@example.invalid','-c','user.name=Fixture','commit','-m','base')
            head=_git(origin,'rev-parse','HEAD').decode().strip()
            source=SourcePin('maldous/uif','develop',head,head,_git(origin,'rev-parse','HEAD^{tree}').decode().strip())
            _git(origin,'update-ref','refs/remotes/canary/develop',head)
            bundle=root/'source.bundle';_git(origin,'bundle','create',str(bundle),'refs/heads/develop','refs/remotes/canary/develop')
            stages=root/'stages';stages.mkdir(mode=0o700)
            stage,receipt=prepare_detached_workspace(stages,bundle,sha256(bundle.read_bytes()).hexdigest(),source)
            prepared=place_prepared_workspace(stages,stage,'UIF-42',source,receipt)
            path=Path(prepared['path'])
            self.assertEqual(_git(path,'rev-parse','refs/remotes/origin/develop').decode().strip(),head)
            issue=SimpleNamespace(id='00000000-0000-4000-8000-000000000042',identifier='UIF-42',title='Fixture',description=None)
            (path/'file').write_text('candidate\n')
            command=publication.command
            def local_remote(workspace,*args):
                if args[:2]==('git','ls-remote'):return head+'\trefs/heads/develop'
                return command(workspace,*args)
            env={'GIT_AUTHOR_NAME':'Fixture','GIT_AUTHOR_EMAIL':'fixture@example.invalid',
                'GIT_COMMITTER_NAME':'Fixture','GIT_COMMITTER_EMAIL':'fixture@example.invalid'}
            with patch.dict(os.environ,env),patch.object(publication,'command',side_effect=local_remote):
                binding=publication.checkpoint(path,issue,1,{'role':'review','repo':'maldous/uif','base':'develop',
                    'origin':'https://github.com/maldous/uif.git'},[])
            self.assertEqual(binding['integration_baseline'],head)
            self.assertNotEqual(binding['candidate'],head)
            self.assertEqual(_git(path,'rev-parse','HEAD').decode().strip(),binding['candidate'])
            from uif.stokowski_cloudflare.native_workspace_preparation import _retain_origin_ref
            before=(path/publication.BINDING).read_bytes()
            _retain_origin_ref(path,source)  # Same owning baseline is a read-only no-op.
            self.assertEqual((path/publication.BINDING).read_bytes(),before)
            self.assertEqual(_git(path,'rev-parse','HEAD').decode().strip(),binding['candidate'])

    def test_origin_baseline_ref_never_replaces_divergent_owned_value(self):
        from uif.stokowski_cloudflare.native_workspace_preparation import _retain_origin_ref
        with tempfile.TemporaryDirectory() as parent:
            root=Path(parent);_git(root,'init','--template=','-b','develop')
            (root/'file').write_text('first\n');_git(root,'add','file')
            _git(root,'-c','user.email=fixture@example.invalid','-c','user.name=Fixture','commit','-m','first')
            first=_git(root,'rev-parse','HEAD').decode().strip()
            (root/'file').write_text('next\n');_git(root,'add','file')
            _git(root,'-c','user.email=fixture@example.invalid','-c','user.name=Fixture','commit','-m','next')
            head=_git(root,'rev-parse','HEAD').decode().strip()
            source=SourcePin('maldous/uif','develop',head,head,_git(root,'rev-parse','HEAD^{tree}').decode().strip())
            _git(root,'update-ref','refs/remotes/origin/develop',first)
            (root/'file').write_text('retained dirty source\n');before=(root/'file').read_bytes()
            with self.assertRaisesRegex(Hold,'tracking_ref_changed'):_retain_origin_ref(root,source)
            self.assertEqual(_git(root,'rev-parse','refs/remotes/origin/develop').decode().strip(),first)
            self.assertEqual((root/'file').read_bytes(),before)
            _git(root,'update-ref','-d','refs/remotes/origin/develop')
            _retain_origin_ref(root,source)
            self.assertEqual(_git(root,'rev-parse','refs/remotes/origin/develop').decode().strip(),head)
