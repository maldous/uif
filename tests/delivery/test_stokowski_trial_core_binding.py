from dataclasses import replace
from hashlib import sha256
import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from uif.native_model_adapter import Unavailable, UnconfirmedTurn
from uif.stokowski_trial_author_transport import TrialAuthorOriginal
from uif.stokowski_trial_core_binding import (
    CoreAuthorWorkspace, adopt_core_trial_postimages, read_core_author_reservation,
)
from uif.stokowski_trial_author_owner import TrialAuthorPostimage, TrialAuthorSource


class _RecordReader:
    @staticmethod
    def _open_scoped_directory(workspace, parts):
        return os.open(workspace.joinpath(*parts), os.O_DIRECTORY | os.O_NOFOLLOW)

    @staticmethod
    def _read_regular_bytes(name, *, max_bytes, dir_fd):
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=dir_fd)
        with os.fdopen(fd, "rb") as stream:
            return stream.read(max_bytes)


class CoreTrialBindingTests(unittest.TestCase):
    def test_exact_native_reservation_and_prepared_source(self):
        with TemporaryDirectory() as directory:
            workspace = Path(directory)
            binding = CoreAuthorWorkspace(workspace, "issue", "FIX-1", "a" * 64, "free",
                                          "b" * 40, (("approved.md", None),))
            original = TrialAuthorOriginal("issue", "a" * 64, 4, 0, "c" * 32)
            metadata = workspace / ".stokowski"
            metadata.mkdir()
            intent = {"route_id": "free", "client": "opencode", "model": "baidu/ernie-5.5-flash-preview:free",
                      "role": "author", "invocation": original.invocation}
            record = {"issue_id": "issue", "identifier": "FIX-1", "scope_sha256": "a" * 64,
                      "run": 4, "attempt": None, "state": "investigate", "kind": "worker",
                      "phase": "report-unknown", "provider_intent": intent,
                      "uif1359_trial_original": {
                          "issue_id": "issue", "identifier": "FIX-1", "workspace": str(workspace),
                          "scope": "a" * 64, "run": 4, "attempt": 0,
                          "intent": intent, "disposition": "unresolved"}}
            prepared = {"issue_id": "issue", "scope_sha256": "a" * 64, "run": 4,
                        "phase": "prepared", "source_comment_id": "controller-comment",
                        "selection": {"repo": "maldous/uif", "commit": "b" * 40},
                        "resolved": {"branch": "stokowski-source/fixture"}}
            (metadata / "settlement.json").write_text(json.dumps(record))
            (metadata / "working-source.json").write_text(json.dumps(prepared))
            selected = read_core_author_reservation(binding, _RecordReader, original)
            self.assertEqual(selected.commit, binding.source_commit)
            with self.assertRaises(Unavailable):
                read_core_author_reservation(binding, _RecordReader, replace(original, run=5))
            with self.assertRaises(Unavailable):
                read_core_author_reservation(binding, _RecordReader, replace(original, invocation="d" * 32))


    def test_adoption_uses_owned_checkout_and_does_not_apply_twice(self):
        with TemporaryDirectory() as directory:
            workspace = Path(directory)
            env = {"PATH": "/usr/bin:/bin", "HOME": "/nonexistent"}
            def git(*args):
                return subprocess.check_output(["git", *args], cwd=workspace, env=env, text=True).strip()

            git("init", "-q")
            document = workspace / "approved.md"
            document.write_bytes(b"before")
            document.chmod(0o644)
            git("add", "approved.md")
            git("-c", "user.email=fixture@example.invalid", "-c", "user.name=Fixture",
                "commit", "-qm", "base")
            commit = git("rev-parse", "HEAD")
            pin = sha256(b"before").hexdigest()
            source = TrialAuthorSource(commit, (("approved.md", pin),))
            binding = CoreAuthorWorkspace(workspace, "issue", "FIX-1", "a" * 64, "free",
                                          commit, source.preimages)
            change = TrialAuthorPostimage("approved.md", pin, b"after")
            excluded = TrialAuthorPostimage(".git/config", None, b"unsafe")
            with self.assertRaises(UnconfirmedTurn):
                adopt_core_trial_postimages(binding, source, (change, excluded), os.getuid())
            self.assertEqual(document.read_bytes(), b"before")
            adopt_core_trial_postimages(binding, source, (change,), os.getuid())
            self.assertEqual(document.read_bytes(), b"after")
            self.assertEqual(git("rev-parse", "HEAD"), commit)
            with self.assertRaises(UnconfirmedTurn):
                adopt_core_trial_postimages(binding, source, (change,), os.getuid())
            self.assertEqual(document.read_bytes(), b"after")
