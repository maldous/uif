from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from uif.handoff_store import Hold, digest
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_publisher_isolation import bind_foo_publisher_isolation, _required_process_role


class PublisherIsolation(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.proc = self.root / "proc"
        self.writer = ControlProcessIdentity(110, "1"*32)
        self.native = ControlProcessIdentity(111, "2"*32)
        self.uid = 1000
        for identity in (self.writer, self.native):
            proc = self.proc / str(identity.pid)
            (proc / "ns").mkdir(parents=True)
            (proc / "ns/mnt").touch()
            (proc / "root").mkdir()
        self.writer_proc = self.proc / str(self.writer.pid)
        self.native_home = self.proc / str(self.native.pid) / "root/home/user"
        self.native_home.mkdir(parents=True)
        self.status = ("Uid:\t1000 1000 1000 1000\nNoNewPrivs:\t1\n"
                       "CapEff:\t0\nCapPrm:\t0\nCapInh:\t0\nCapAmb:\t0\n")
        (self.writer_proc / "status").write_text(self.status)
        self.config = SimpleNamespace(installation_sha256="a"*64, release_sha256="b"*64,
            native_workspace_endpoint=SimpleNamespace(uid=self.uid), workspace_root=Path("/work"))
        self.profile = {"schema":"uif.foo-normal-git-publisher-profile/1",
                        "installation_sha256":"a"*64, "release_sha256":"b"*64,
                        "execution":{"home":"/home/user","publisher_git_config":"/opt/pub/gitconfig",
                                     "publisher_git_config_sha256":"c"*64,
                                     "uid":self.uid,"workspace_root":"/work"}}

    def call(self, observe_native=None):
        module = "uif.stokowski_foo_publisher_isolation"
        native_home_stat = self.native_home.lstat()
        original_lstat = Path.lstat

        def lstat(path):
            if path == self.native_home:
                return SimpleNamespace(st_uid=1000, st_mode=native_home_stat.st_mode,
                    st_dev=native_home_stat.st_dev, st_ino=native_home_stat.st_ino)
            return original_lstat(path)

        def project_path(path):
            return self.proc if path == "/proc" else Path(path)

        with patch(module + ".protected_record", return_value=self.profile), \
             patch(module + ".Path", side_effect=project_path), \
             patch(module + ".os.getresuid", return_value=(0,0,0)), \
             patch(module + "._root_owned_config", return_value=(23,42)), \
             patch.object(Path, "lstat", lstat):
            bind = bind_foo_publisher_isolation(configuration=self.config,
                profile_path=Path("/opt/profile.json"), profile_sha256=digest(self.profile),
                observe_native=observe_native or (lambda: self.native))
            return bind(writer=self.writer, writer_uid=self.uid, observe_writer=lambda:self.writer)

    def test_distinct_incarnations_masked_home_and_protected_config(self):
        readback = self.call()
        self.assertNotEqual(readback.writer_namespace, readback.publisher_namespace)
        self.assertEqual(readback.publisher_config, (23,42))
        (self.writer_proc / "root/home/user").mkdir(parents=True)
        with self.assertRaisesRegex(Hold, "home_visible"):
            self.call()

    def test_changing_native_identity_invalidates_readback(self):
        with self.assertRaisesRegex(Hold, "isolation_changed"):
            self.call(Mock(side_effect=[self.native,ControlProcessIdentity(111, "3"*32)]))

    def test_author_must_not_have_elevated_credentials(self):
        _required_process_role(self.writer_proc, self.uid)
        (self.writer_proc / "status").write_text(self.status.replace("CapPrm:\t0","CapPrm:\t2"))
        with self.assertRaisesRegex(Hold, "author_role"):
            _required_process_role(self.writer_proc, self.uid)
