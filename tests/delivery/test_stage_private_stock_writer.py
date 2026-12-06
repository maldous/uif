import builtins
from contextlib import ExitStack, redirect_stdout
from hashlib import sha256
from io import BytesIO, StringIO
import os
from pathlib import Path
from stat import S_IFMT, S_IFREG
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from tools.delivery import guarded_service_upgrade as upgrade
from tools.delivery import stage_private_stock_writer as stage
from tools.delivery.stage_private_stock_writer import (
    build_private_writer_bundle,
    render_private_writer_proposal,
)
from uif import stokowski_stock_launch_boundary as launch


RELEASE = "uif1359-stock-writer-54d9134"
SERVICE = RELEASE + ".service"
PROFILE = f"/var/lib/uif-stokowski/{RELEASE}/profile"
SOCKET = f"unix:///run/{RELEASE}/app.sock"
EXECUTABLE = ("/usr/lib/node_modules/@openai/codex/node_modules/@openai/codex-linux-x64/"
              "vendor/x86_64-unknown-linux-musl/bin/codex")
POLICY_BYTES = b"synthetic UIF writer tool policy"
POLICY_PIN = sha256(POLICY_BYTES).hexdigest()
POLICY = f"/etc/uif-stokowski/{RELEASE}/policies/{POLICY_PIN}/config.toml"
PROJECT = Path(__file__).resolve().parents[2]


class PrivateStockWriterStageTest(TestCase):
    def setUp(self):
        self.unit = render_private_writer_proposal(POLICY_PIN)

    def test_bundle_preserves_exact_issuer_unit_and_fixed_working_directory(self):
        self.assertEqual(render_private_writer_proposal(POLICY_PIN), self.unit)
        self.assertEqual(build_private_writer_bundle(self.unit, sha256(self.unit).hexdigest()), {
            SERVICE: self.unit,
            f"{SERVICE}.d/40-protected-working-directory.conf": (
                f"[Service]\nWorkingDirectory=/opt/uif-stokowski/{RELEASE}/stock-writer-cwd\n"
            ).encode("ascii"),
        })
        for line in (
            "Type=simple", "User=1000", f"RuntimeDirectory={RELEASE}", "RuntimeDirectoryMode=0700",
            "UMask=0077", "ProtectHome=yes", "PrivateTmp=no", f"BindReadOnlyPaths={POLICY}:{PROFILE}/config.toml",
        ):
            self.assertIn(line.encode("ascii"), self.unit.splitlines())
        self.assertIn(f"HOME={PROFILE}".encode("ascii"), self.unit)
        self.assertIn(f"CODEX_HOME={PROFILE}".encode("ascii"), self.unit)
        self.assertIn(f"ExecStart={EXECUTABLE} ".encode("ascii"), self.unit)
        self.assertIn(b'forced_login_method="chatgpt"', self.unit)
        self.assertIn(f"app-server --listen {SOCKET}\n".encode("ascii"), self.unit)

    def test_requires_independent_pin_for_the_complete_unit_bytes(self):
        wrong_pin = sha256(self.unit + b"\n").hexdigest()
        for pin in (wrong_pin, "", wrong_pin.upper(), None):
            with self.subTest(pin=pin), self.assertRaises(ValueError):
                build_private_writer_bundle(self.unit, pin)
        actual_pin = sha256(self.unit).hexdigest()
        with self.assertRaises(ValueError):
            build_private_writer_bundle(self.unit + b"\n", actual_pin)

    def test_peer_identity_and_launch_are_rejected_even_with_new_exact_digest(self):
        for original, replacement in (
            (b"User=1000\n", b"User=0\n"),
            (RELEASE.encode("ascii"), b"offmenu-private-stock-writer"),
            (SOCKET.encode("ascii"), b"unix:///run/codex-app-server/app.sock"),
            (EXECUTABLE.encode("ascii"), b"/usr/local/bin/codex"),
            (b"ExecStart=", b"ExecStartPre=/usr/bin/true\nExecStart="),
            (b"PrivateTmp=no\n", b"PrivateTmp=yes\n"),
            (PROFILE.encode("ascii"), b"/home/user/.codex"),
            (b"ProtectHome=yes\n", b"ProtectHome=no\n"),
        ):
            with self.subTest(original=original, replacement=replacement):
                self.assertIn(original, self.unit)
                changed = self.unit.replace(original, replacement)
                self.assertNotEqual(changed, self.unit)
                with self.assertRaises(ValueError):
                    build_private_writer_bundle(changed, sha256(changed).hexdigest())

    def test_policy_pin_is_canonical_and_exactly_bound_read_only(self):
        for pin in (None, "", "a" * 63, "g" * 64, POLICY_PIN.upper(), "../config.toml"):
            with self.subTest(pin=pin), self.assertRaises(ValueError):
                render_private_writer_proposal(pin)
        pin = POLICY_PIN.encode("ascii")
        bind = f"BindReadOnlyPaths={POLICY}:{PROFILE}/config.toml\n".encode("ascii")
        for old, new in ((pin, b"g" * 64), (bind, b""), (b"BindReadOnlyPaths=", b"BindPaths=")):
            with self.subTest(old=old, new=new):
                self.assertIn(old, self.unit)
                changed = self.unit.replace(old, new)
                with self.assertRaises(ValueError):
                    build_private_writer_bundle(changed, sha256(changed).hexdigest())

    def test_cli_archives_reproducible_members_and_emits_no_partial_zip_on_pin_failure(self):
        with TemporaryDirectory() as directory:
            def cli(*args, data=b"", check=True):
                return subprocess.run(
                    [sys.executable, str(PROJECT / "tools/delivery/stage_private_stock_writer.py"), *args],
                    input=data, capture_output=True, check=check, cwd=directory, timeout=10,
                    env={"PYTHONPATH": str(PROJECT / "src")},
                )

            proposal = cli("--propose", POLICY_PIN).stdout
            self.assertEqual(proposal, self.unit)
            unit_pin = sha256(proposal).hexdigest()
            first = cli("--bundle", unit_pin, data=proposal).stdout
            self.assertEqual(first, cli("--bundle", unit_pin, data=proposal).stdout)
            refused = cli("--bundle", "0" * 64, data=proposal, check=False)
            self.assertNotEqual(refused.returncode, 0)
            self.assertEqual(refused.stdout, b"")

        with ZipFile(BytesIO(first)) as archive:
            expected = build_private_writer_bundle(proposal, unit_pin)
            self.assertEqual(archive.namelist(), list(expected))
            for entry in archive.infolist():
                self.assertEqual(archive.read(entry), expected[entry.filename])
                self.assertEqual(entry.create_system, 3)
                self.assertEqual(entry.external_attr >> 16, S_IFREG | 0o444)
                self.assertEqual(entry.date_time, (1980, 1, 1, 0, 0, 0))


class PrivateStockWriterOwnerMaterialTest(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.policy_root = self.root / "approved-policies"
        self.policy = self.policy_root / POLICY_PIN / "config.toml"
        self.policy.parent.mkdir(parents=True)
        self.policy.write_bytes(POLICY_BYTES)
        self.policy.chmod(0o444)
        self.binary = self.root / "stock-codex"
        self.binary.write_bytes(b"disposable stock binary marker")
        self.binary.chmod(0o555)
        self.binary_pin = sha256(self.binary.read_bytes()).hexdigest()
        self.profile = self.root / "profile"
        self.profile.mkdir(mode=0o700)
        self.profile_uid = 1000
        # Presence of a file here must never result in even a metadata read.
        (self.profile / "auth.json").touch(mode=0o600)
        self.target = self.profile / "config.toml"
        self.target.touch(mode=0o600)
        self.launch_root = self.root / "releases"
        working_directory = self.launch_root / RELEASE / "stock-writer-cwd"
        working_directory.mkdir(parents=True)
        for marker in (".agents", ".aws", ".codex", ".git"):
            (working_directory / marker).mkdir(mode=0o555)
        working_directory.chmod(0o555)
        for directory in (self.policy.parent, self.policy_root, self.launch_root / RELEASE, self.launch_root):
            directory.chmod(0o755)
        self.opened = []
        self.profile_stats = []

    @staticmethod
    def facts(info, *, uid=0, mode=None):
        return SimpleNamespace(
            st_uid=uid, st_gid=0, st_mode=info.st_mode if mode is None else mode,
            st_nlink=info.st_nlink, st_size=info.st_size, st_dev=info.st_dev, st_ino=info.st_ino,
            st_ctime_ns=info.st_ctime_ns,
        )

    def verify_material(self, *, hash_reader=None, before_profile_open=None,
                        after_target_stat=None, via_cli=False):
        real_lstat, real_iterdir = Path.lstat, Path.iterdir
        real_path_open, real_builtin_open = Path.open, builtins.open
        profile_fds = []

        def refuse_profile_access(path):
            if not isinstance(path, int):
                candidate = Path(os.fsdecode(path))
                self.assertNotIn(self.profile, (candidate, *candidate.parents))

        def fixture_lstat(path):
            if path == self.profile:
                self.profile_stats.append(path)
                return self.facts(real_lstat(path), uid=self.profile_uid)
            refuse_profile_access(path)
            info = real_lstat(path)
            if path in self.root.parents:
                # The test fixture lives under sticky /tmp. Substitute only
                # its ancestor custody metadata so the real checks can run.
                return self.facts(info, mode=S_IFMT(info.st_mode) | 0o755)
            self.assertTrue(path == self.root or self.root in path.parents)
            return self.facts(info)

        def fixture_open(path, flags):
            if path == self.profile:
                self.assertEqual(flags, os.O_DIRECTORY | os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
                if before_profile_open is not None:
                    before_profile_open()
                fd = os.open(path, flags)
                profile_fds.append(fd)
                return fd
            self.assertIn(path, (self.binary, self.policy))
            self.opened.append(path)
            return os.open(path, flags)

        def fixture_stat(path, *, dir_fd, follow_symlinks):
            self.assertEqual(path, "config.toml")
            self.assertEqual(profile_fds, [dir_fd])
            self.assertFalse(follow_symlinks)
            self.profile_stats.append(self.target)
            info = os.stat(path, dir_fd=dir_fd, follow_symlinks=follow_symlinks)
            if after_target_stat is not None:
                after_target_stat()
            return info

        def fixture_fstat(fd):
            return self.facts(os.fstat(fd), uid=self.profile_uid if fd in profile_fds else 0)

        def deny_profile_use(real_method):
            def checked(path, *args, **kwargs):
                refuse_profile_access(path)
                return real_method(path, *args, **kwargs)
            return checked

        guarded_os = SimpleNamespace(**(vars(os) | {
            "open": fixture_open, "fstat": fixture_fstat, "stat": fixture_stat,
            "listdir": deny_profile_use(os.listdir), "scandir": deny_profile_use(os.scandir),
            "chdir": deny_profile_use(os.chdir),
        }))
        with ExitStack() as stack:
            stack.enter_context(patch.multiple(stage, _EXECUTABLE=str(self.binary), _BUILD=self.binary_pin,
                                               _POLICY_ROOT=str(self.policy_root), _PROFILE=str(self.profile),
                                               os=guarded_os))
            stack.enter_context(patch.object(upgrade, "os", guarded_os))
            stack.enter_context(patch.object(launch, "_RELEASE_ROOT", self.launch_root))
            stack.enter_context(patch.object(Path, "lstat", fixture_lstat))
            stack.enter_context(patch.object(Path, "iterdir", deny_profile_use(real_iterdir)))
            stack.enter_context(patch.object(Path, "open", deny_profile_use(real_path_open)))
            stack.enter_context(patch.object(builtins, "open", deny_profile_use(real_builtin_open)))
            if hash_reader is not None:
                stack.enter_context(patch.object(stage.hashlib, "file_digest", side_effect=hash_reader))
            if via_cli:
                stage.main(["--check-owner-material", POLICY_PIN])
            else:
                stage.verify_owner_material(POLICY_PIN)

    def test_exact_executable_and_policy_read_with_only_profile_and_bind_target_metadata(self):
        output = StringIO()
        with redirect_stdout(output):
            self.verify_material(via_cli=True)
        self.assertEqual(output.getvalue(), "writer_layout_and_policy_verified=true\n")
        self.assertEqual(self.opened, [self.binary, self.policy])
        self.assertEqual(self.profile_stats, [self.profile, self.target, self.profile])

    def test_rejects_policy_bytes_that_do_not_match_the_approved_digest(self):
        self.policy.chmod(0o644)
        self.policy.write_bytes(b"changed policy")
        self.policy.chmod(0o444)
        with self.assertRaisesRegex(ValueError, "differs from its pin"):
            self.verify_material()
        self.assertEqual(self.opened, [self.binary, self.policy])
        self.assertEqual(self.profile_stats, [])

    def test_rejects_nontraversable_executable_or_unreadable_policy_for_service(self):
        self.binary.chmod(0o544)
        with self.assertRaisesRegex(ValueError, "executable mode excludes the service"):
            self.verify_material()
        self.binary.chmod(0o555)
        self.policy.chmod(0o440)
        with self.assertRaisesRegex(ValueError, "policy mode excludes the service"):
            self.verify_material()
        self.assertEqual(self.opened, [self.binary, self.binary, self.policy])
        self.assertEqual(self.profile_stats, [])

    def test_rejects_profile_wrong_owner_unsafe_mode_or_symlink(self):
        self.profile_uid = 883
        with self.assertRaisesRegex(ValueError, "private UID 1000 writer profile"):
            self.verify_material()
        self.profile_uid = 1000
        self.profile.chmod(0o750)
        with self.assertRaisesRegex(ValueError, "private UID 1000 writer profile"):
            self.verify_material()
        private_target = self.root / "legacy-profile"
        self.profile.rename(private_target)
        private_target.chmod(0o700)
        self.profile.symlink_to(private_target, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "private UID 1000 writer profile"):
            self.verify_material()
        self.assertEqual(self.profile_stats, [self.profile] * 3)

    def test_rejects_bind_target_symlink_directory_and_hardlink(self):
        fixture_other = self.root / "other.toml"
        fixture_other.touch(mode=0o600)
        self.target.unlink()
        self.target.symlink_to(fixture_other)
        with self.assertRaises(ValueError):
            self.verify_material()
        self.target.unlink()
        self.target.mkdir()
        with self.assertRaises(ValueError):
            self.verify_material()
        self.target.rmdir()
        self.target.hardlink_to(fixture_other)
        with self.assertRaises(ValueError):
            self.verify_material()
        self.assertEqual(self.profile_stats, [self.profile, self.target] * 3)
        self.assertEqual(self.opened, [self.binary, self.policy] * 3)

    def test_rejects_profile_directory_swap_before_mountpoint_metadata(self):
        standby = self.root / "standby-profile"
        standby.mkdir(mode=0o700)
        (standby / "config.toml").touch(mode=0o600)

        def replace_profile():
            self.profile.rename(self.root / "original-profile")
            standby.rename(self.profile)

        with self.assertRaisesRegex(ValueError, "profile changed during observation"):
            self.verify_material(before_profile_open=replace_profile)
        self.assertEqual(self.profile_stats, [self.profile])

    def test_rejects_profile_mode_drift_on_same_inode_before_and_after_target_stat(self):
        inode = self.profile.stat().st_ino

        def widen_fixture_mode():
            self.profile.chmod(0o750)

        for hook in ("before_profile_open", "after_target_stat"):
            with self.subTest(hook=hook), self.assertRaisesRegex(ValueError, "profile changed during observation"):
                self.profile.chmod(0o700)
                self.verify_material(**{hook: widen_fixture_mode})
        self.assertEqual(self.profile.stat().st_ino, inode)
        self.assertEqual(self.profile_stats.count(self.target), 1)

    def test_rejects_policy_path_swap_even_with_identical_bytes(self):
        replacement = self.policy.with_name("replacement.toml")
        replacement.write_bytes(POLICY_BYTES)
        real_digest = stage.hashlib.file_digest
        original_inode = self.policy.stat().st_ino

        def file_digest(stream, name):
            result = real_digest(stream, name)
            if os.fstat(stream.fileno()).st_ino == original_inode:
                replacement.replace(self.policy)
            return result

        with self.assertRaisesRegex(ValueError, "changed or differs from its pin"):
            self.verify_material(hash_reader=file_digest)
        self.assertEqual(self.policy.read_bytes(), POLICY_BYTES)
        self.assertNotEqual(self.policy.stat().st_ino, original_inode)
        self.assertEqual(self.profile_stats, [])
