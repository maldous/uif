import importlib.util
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "operations" / "uat.py"
SPEC = importlib.util.spec_from_file_location("operations_uat_tool", SCRIPT)
uat = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(uat)

TARGET = {
    "repository": "maldous/uif",
    "branch": "feature/review",
    "revision": "a" * 40,
    "artifact": "sha256:" + "b" * 64,
    "deployment": "preview.22",
}


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name) / "evidence"
        self.directory.mkdir(mode=0o700)
        self.report = self.write("report.json", b'{"private":"sample"}')
        self.trace = self.directory / "capture.zip"
        with ZipFile(self.trace, "x") as archive:
            archive.writestr("trace.trace", "{}\n")
        self.trace.chmod(0o600)

    def write(self, name, data):
        path = self.directory / name
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
            file.write(data)
        return path

    def make_index(self):
        return uat.create_index(self.directory, TARGET, [
            ("report", self.report.name), ("trace", self.trace.name),
        ])

    def test_verify_binds_identity_bytes_and_digest(self):
        result = self.make_index()
        digest = result["index_sha256"]
        saved = (self.directory / uat.INDEX).read_bytes()
        self.assertNotIn(b'"private"', saved)
        self.assertEqual(uat.verify_index(self.directory, TARGET, digest), result)

        for field, changed in {
            "repository": "another/project",
            "branch": "feature/other",
            "revision": "d" * 40,
            "artifact": "sha256:" + "c" * 64,
            "deployment": "preview.23",
        }.items():
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "target"):
                uat.verify_index(self.directory, {**TARGET, field: changed}, digest)
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            uat.verify_index(self.directory, TARGET, "f" * 64)
        with self.assertRaises(FileExistsError):
            self.make_index()
        self.assertEqual((self.directory / uat.INDEX).read_bytes(), saved)
        self.report.write_bytes(self.report.read_bytes().replace(b"sample", b"edited"))
        with self.assertRaisesRegex(ValueError, "indexed bytes"):
            uat.verify_index(self.directory, TARGET, digest)
        self.report.unlink()
        with self.assertRaises(FileNotFoundError):
            uat.verify_index(self.directory, TARGET, digest)

    def test_reject_unsafe_paths_aliases_and_bounds(self):
        (self.directory / "folder").symlink_to(self.directory, target_is_directory=True)
        (self.directory / "link.json").symlink_to(self.report)
        hardlink = self.directory / "linked.json"
        os.link(self.report, hardlink)
        os.mkfifo(self.directory / "pipe.json", 0o600)
        for name in ("/index.json", "../report.json", "file\\name.json", "bad\n.json",
                     "folder/report.json", "link.json", "linked.json", "pipe.json", uat.INDEX):
            with self.subTest(name=name), self.assertRaises((ValueError, OSError)):
                uat.create_index(self.directory, TARGET, [("report", name)])
        with self.assertRaises(ValueError):
            uat.create_index(self.directory, TARGET, [("report", "a.json"), ("report", "A.json")])
        with self.assertRaises(ValueError):
            uat.create_index(self.directory, TARGET, [("report", "a.json")] * 65)
        hardlink.unlink()
        with patch.multiple(uat, MAX_FILE=4, MAX_BYTES=4), self.assertRaisesRegex(ValueError, "size bounds"):
            self.make_index()
        self.report.chmod(0o644)
        with self.assertRaisesRegex(ValueError, "owner-only"):
            self.make_index()
        self.assertFalse((self.directory / uat.INDEX).exists())

    def test_supports_all_evidence_types_without_disclosing_contents(self):
        screenshot = self.write("test-results/desktop.png", b"image")
        video = self.write("test-results/flow.webm", b"video")
        options = ["--root", str(self.directory)]
        for field, value in TARGET.items():
            options.extend(["--" + field, value])
        command = [sys.executable, str(SCRIPT)]
        indexed = subprocess.run([
            *command, "index", *options, "--report", self.report.name, "--trace", self.trace.name,
            "--screenshot", str(screenshot.relative_to(self.directory)),
            "--video", str(video.relative_to(self.directory)),
        ], check=True, capture_output=True, text=True)
        summary = json.loads(indexed.stdout)
        self.assertEqual(set(summary), {"index_sha256", "files", "bytes"})
        self.assertEqual(summary["files"], 4)
        checked = subprocess.run([
            *command, "verify", *options, "--index-sha256", summary["index_sha256"],
        ], check=True, capture_output=True, text=True)
        self.assertEqual(json.loads(checked.stdout), summary)

    def test_viewer_stages_only_the_verified_trace_on_loopback(self):
        index = self.make_index()
        cli = self.write("playwright/cli.js", b"// test double")
        staged_folders = []

        def run(arguments, **kwargs):
            if arguments[-1] == "--version":
                return subprocess.CompletedProcess(arguments, 0, "Version " + uat.PLAYWRIGHT_VERSION)
            self.assertEqual(arguments[2:-1], ["show-trace", "--host", "127.0.0.1", "--port", "0"])
            staged = Path(arguments[-1])
            staged_folders.append(staged.parent)
            self.assertEqual(staged.parent.parent, self.directory)
            self.assertEqual(list(staged.parent.iterdir()), [staged])
            self.assertEqual(staged.stat().st_mode & 0o777, 0o600)
            self.assertEqual(staged.read_bytes(), self.trace.read_bytes())
            return subprocess.CompletedProcess(arguments, 0)

        with patch.object(uat.subprocess, "run", side_effect=run):
            uat.view_trace(self.directory, TARGET, index["index_sha256"], self.trace.name, cli)
            with self.assertRaisesRegex(ValueError, "present in the verified index"):
                uat.view_trace(self.directory, TARGET, index["index_sha256"], self.report.name, cli)
        self.assertEqual(len(staged_folders), 1)
        self.assertFalse(staged_folders[0].exists())

        old_version = subprocess.CompletedProcess([], 0, "Version 0.0.1")
        with (
            patch.object(uat.subprocess, "run", return_value=old_version) as run,
            self.assertRaisesRegex(ValueError, "reviewed pin"),
        ):
            uat.view_trace(self.directory, TARGET, index["index_sha256"], self.trace.name, cli)
        run.assert_called_once()
        self.assertFalse(list(self.directory.glob(".uat-trace-*")))

        with patch.object(uat, "MAX_TRACE_DIRECTORY", 1), self.assertRaisesRegex(ValueError, "directory exceeds"):
            uat._check_trace(self.trace)


if __name__ == "__main__":
    unittest.main()
