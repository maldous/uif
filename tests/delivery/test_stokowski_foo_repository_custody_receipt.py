from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from uif.handoff_store import Hold, decode
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_normal_git_custody import NormalGitCustodyOriginal
from uif.stokowski_foo_publisher_isolation import PublisherIsolationReadback
from uif.stokowski_foo_repository_custody_receipt import (
    _approved_local_config, _metadata, bind_foo_repository_custody_receipt,
)

CLEAN = (b'[core]\n\trepositoryformatversion = 0\n\tfilemode = true\n\tbare = false\n'
         b'\tlogallrefupdates = true\n[remote "origin"]\n\turl = https://github.com/maldous/uif.git\n')


class RepositoryCustodyReceiptTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.workspace = self.root / "uif/work"
        self.git = self.workspace / ".git"
        self.git.mkdir(mode=0o700, parents=True)
        self.config = self.git / "config"
        self.config.write_bytes(CLEAN)
        info = self.workspace.lstat()
        self.original = NormalGitCustodyOriginal(self.workspace, (info.st_dev,info.st_ino),
                        "issue", "1"*64, "attempt", "2"*32, "3"*64, "4"*64)

    def test_config_custody_does_not_accept_an_executable_or_second_layer(self):
        self.assertTrue(_approved_local_config(CLEAN))
        self.assertEqual(len(_metadata(Path("/"), self.original)),5)
        changed = (
            CLEAN + b'[include]\n\tpath = evil\n',
            CLEAN + b'[credential]\n\thelper = !external-program\n',
            CLEAN.replace(b'github.com/maldous/uif.git', b'example.invalid/maldous/uif.git'),
        )
        for raw in changed:
            self.config.write_bytes(raw)
            with self.assertRaisesRegex(Hold, "custody_config"):
                _metadata(Path("/"),self.original)
        self.config.write_bytes(CLEAN)
        (self.git / "config.worktree").touch()
        with self.assertRaisesRegex(Hold, "shared_git"):
            _metadata(Path("/"),self.original)

    def test_no_retention_if_current_custody_changes(self):
        config = SimpleNamespace(native_workspace_endpoint=SimpleNamespace(uid=1000),
            workspace_root=self.workspace.parent, installation_sha256="5"*64)
        enrollment = {"receipt_root":str(self.root/"receipts"), "publisher_identity_sha256":"6"*64}
        profile = {"execution":{"publisher_identity_sha256":"6"*64, "publisher_git_config_sha256":"7"*64,
                                 "uid":1000,"workspace_root":str(self.workspace.parent)}}
        native, writer = ControlProcessIdentity(11,"1"*32),ControlProcessIdentity(12,"2"*32)
        readback = PublisherIsolationReadback(120,110,(1,2),(1,3),"7"*64)
        link = bind_foo_repository_custody_receipt(configuration=config,enrollment=enrollment,
                    publisher_profile=profile)
        module = "uif.stokowski_foo_repository_custody_receipt"
        key = Mock(return_value=None)
        data = (4,5,6,7,"8"*64)
        records = {}

        def retain(_root, name, raw, _limit):
            self.assertEqual(key.call_count,1)
            records[name] = decode(raw)

        path_stat = Path.stat
        def stat_for(path, *args, **kwargs):
            if str(path) in ("/proc/11/ns/mnt","/proc/12/ns/mnt"):
                return SimpleNamespace(st_ino=110 if "/11/" in str(path) else 120)
            return path_stat(path,*args,**kwargs)

        with patch(module + ".os.getresuid", return_value=(0,0,0)), \
             patch.object(Path,"stat",stat_for), patch(module + "._metadata", return_value=data), \
             patch(module + "._retain_handoff_original", side_effect=retain) as persist, \
             patch(module + ".protected_record", side_effect=lambda path:records[path.name]):
            key.side_effect = Hold("claim_changed")
            with self.assertRaisesRegex(Hold,"claim_changed"):
                link(self.original,native,writer=writer,isolation=readback,assert_current=key)
            persist.assert_not_called()
            key.reset_mock()
            key.side_effect = None
            receipt = link(self.original,native,writer=writer,isolation=readback,assert_current=key)
            self.assertEqual(receipt.config_sha256,data[-1])
            self.assertEqual(key.call_count,2)
