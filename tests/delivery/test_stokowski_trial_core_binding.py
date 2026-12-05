from dataclasses import replace
from hashlib import sha256
import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from uif.native_model_adapter import OpenCodeProcess, Unavailable, UnconfirmedTurn
from uif.stokowski_trial_author_transport import TrialAuthorOriginal
from uif.stokowski_trial_core_binding import (
    CoreAuthorScope, CoreAuthorWorkspace, _verify_core_preimages, adopt_core_trial_postimages,
    bind_core_trial_receiver, read_core_author_reservation, resolve_core_author_workspace,
)
from uif.stokowski_trial_author_owner import TrialAuthorExit, TrialAuthorOwner, TrialAuthorPostimage, TrialAuthorSource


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


    def test_ordinary_receiver_uses_core_original_without_trial_authority(self):
        from dataclasses import asdict
        from uif.provider_pool import ProviderRoute
        from uif.stokowski_ordinary_openrouter import ExactOpenRouterOffer
        from uif.stokowski_trial_core_binding import OrdinaryCoreAuthorScope
        from uif.stokowski_trial_author_transport import OrdinaryAuthorEndpoint
        from uif.stokowski_trial_foo_site import render_foo_trial_units
        issue_id = "00000000-0000-0000-0000-000000000001"
        digest = "a" * 64
        route = ProviderRoute(
            "free", "openrouter", "opencode", "fixture/author-20261205:free",
            digest, digest, digest, digest, "workspace", "project", "maldous/uif", frozenset({"author"}),
        )
        original = TrialAuthorOriginal(issue_id, digest, 2, 0, "c" * 32)
        endpoint = OrdinaryAuthorEndpoint(Path("/run/uif-ordinary-author") / issue_id / "owner.sock",
                                         0, 1000, issue_id, digest)
        with TemporaryDirectory() as top:
            root = Path(top)
            checkout = root / "UIF-777"
            checkout.mkdir()
            env = {"PATH": "/usr/bin:/bin", "HOME": "/nonexistent"}
            def git(*args):
                return subprocess.check_output(["git", *args], cwd=checkout, env=env, text=True).strip()
            git("init", "-q")
            (checkout / "approved.md").write_text("before")
            git("add", "approved.md")
            git("-c", "user.email=fixture@example.invalid", "-c", "user.name=Fixture",
                "commit", "-qm", "base")
            commit = git("rev-parse", "HEAD")
            metadata = checkout / ".stokowski"
            metadata.mkdir()
            (metadata / "working-source.json").write_text(json.dumps({
                "issue_id": issue_id, "scope_sha256": digest, "run": 2, "phase": "prepared",
                "source_comment_id": "fixture-source",
                "selection": {"repo": "maldous/uif", "ref": "refs/heads/develop",
                              "commit": commit, "branch": git("branch", "--show-current")},
            }))
            selected = asdict(route) | {"roles": ["author"]}
            record = {"issue_id": issue_id, "identifier": checkout.name, "scope_sha256": digest,
                      "run": 2, "attempt": 0, "state": "investigate", "kind": "worker",
                      "phase": "report-unknown", "provider_intent": {
                          "role": "author", "route_id": route.route_id, "client": route.client,
                          "model": route.model, "invocation": original.invocation, "selected_route": selected,
                          "openrouter_offer": asdict(ExactOpenRouterOffer(
                              route.model, route.model.removesuffix(":free"), "Fixture", "fixture", "author-eid",
                              "author", digest, 1, 10,
                          )),
                      }}
            record["uif1359_ordinary_author_original"] = {
                "issue_id": issue_id, "identifier": checkout.name, "workspace": str(checkout),
                "scope": digest, "run": 2, "attempt": 0, "intent": record["provider_intent"],
                "disposition": "unresolved",
            }
            path = metadata / "settlement.json"
            path.write_text(json.dumps(record))
            with (
                patch("uif.stokowski_trial_core_binding._ORDINARY_UIF_ROOT", root),
                patch("uif.stokowski_trial_core_binding.KEY_SHA256", digest),
            ):
                scope = OrdinaryCoreAuthorScope(checkout, issue_id, checkout.name, digest, "free",
                                               ("approved.md",), 1000, route)
            if os.getuid() != 1000:
                self.skipTest("ordinary author Git fixture requires the enrolled UID")
            source = read_core_author_reservation(scope, _RecordReader, original)
            self.assertEqual(source.commit, commit)
            change = TrialAuthorPostimage("approved.md", sha256(b"before").hexdigest(), b"after")
            process = OpenCodeProcess(True, 0, "synthetic", "")
            launch = Mock(return_value=TrialAuthorExit(
                process=process, unit_invocation="d" * 32, author_uid=60001,
                child_tree_gone=True, source_commit=source.commit, postimages=(change,),
            ))
            owner = TrialAuthorOwner(1000, lambda attempt: source, launch, Mock(), Mock(), Mock())
            verify = Mock(side_effect=UnconfirmedTurn("No verified generation"))
            def handle(_connection, _endpoint, resolve, **_options):
                return resolve("run", original, "synthetic")
            with (
                patch("uif.stokowski_trial_author_transport.serve_trial_author", side_effect=handle),
                patch("uif.stokowski_trial_core_binding.adopt_core_trial_postimages") as adopt,
            ):
                receive = bind_core_trial_receiver(endpoint, scope, _RecordReader, owner,
                                                   verify_before_adopt=verify)
                with self.assertRaisesRegex(UnconfirmedTurn, "No verified generation"):
                    receive(object())
                verify.assert_called_once_with(original)
                launch.assert_called_once()
                adopt.assert_not_called()
                owner.adopt.assert_not_called()
                self.assertEqual((checkout / "approved.md").read_text(), "before")
            selected["credential_epoch_sha256"] = "b" * 64
            path.write_text(json.dumps(record))
            with self.assertRaises(Unavailable):
                read_core_author_reservation(scope, _RecordReader, original)
        units = render_foo_trial_units(socket_path=endpoint.path, receiver=Path("/opt/receiver"),
                                       group="user", ordinary_issue_id=issue_id)
        self.assertTrue(all(name.startswith("uif-ordinary-author-") for name in units))

    def test_ordinary_reviewer_requires_dated_model_and_same_key_identity(self):
        from uif.provider_pool import ProviderRoute
        from uif.stokowski_ordinary_hosted_ports import bind_ordinary_reviewer_port
        from uif.stokowski_trial_openrouter_readback import EXACT_REVIEW_MODEL, REVIEW_MODEL
        author = ProviderRoute(
            "free-author", "openrouter", "opencode", "baidu/ernie-5.5-flash-preview:free",
            *("a" * 64,) * 4, "workspace", "project", "maldous/uif", frozenset({"author"}),
        )
        review = replace(author, route_id="hosted-review", model=EXACT_REVIEW_MODEL,
                         roles=frozenset({"review"}))
        port = bind_ordinary_reviewer_port(review, shared_key_author=author, max_prompt_bytes=4096)
        self.assertEqual(port.route, review)
        self.assertEqual(port.sender.role, "review")
        for wrong in (
            replace(review, model="fixture/review-latest:free"),
            replace(review, account_sha256="b" * 64),
            replace(review, credential_epoch_sha256="b" * 64),
        ):
            with self.assertRaises(ValueError):
                bind_ordinary_reviewer_port(wrong, shared_key_author=author, max_prompt_bytes=4096)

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
            original = TrialAuthorOriginal("issue", "a" * 64, 2, 0, "c" * 32)
            scope = CoreAuthorScope(workspace, "issue", "FIX-1", "a" * 64, "free",
                                    ("approved.md",), os.getuid())
            metadata = workspace / ".stokowski"
            metadata.mkdir()
            (metadata / "working-source.json").write_text(json.dumps({
                "issue_id": "issue", "scope_sha256": "a" * 64, "run": 2, "phase": "prepared",
                "selection": {"repo": "maldous/uif", "ref": "refs/heads/develop", "commit": commit},
            }))
            self.assertEqual(resolve_core_author_workspace(scope, _RecordReader, original), binding)
            document.write_bytes(b"dirty")
            self.assertEqual(resolve_core_author_workspace(scope, _RecordReader, original), binding)
            document.write_bytes(b"before")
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


    def test_partial_write_is_detected_before_another_author_reservation(self):
        with TemporaryDirectory() as directory:
            workspace = Path(directory)
            env = {"PATH": "/usr/bin:/bin", "HOME": "/nonexistent"}
            def git(*args):
                return subprocess.check_output(["git", *args], cwd=workspace, env=env, text=True).strip()

            git("init", "-q")
            paths = ("a.md", "b.md")
            for name in paths:
                path = workspace / name
                path.write_bytes(b"before")
                path.chmod(0o644)
            git("add", *paths)
            git("-c", "user.email=fixture@example.invalid", "-c", "user.name=Fixture", "commit", "-qm", "Fixture")
            commit = git("rev-parse", "HEAD")
            preimages = tuple((name, sha256(b"before").hexdigest()) for name in paths)
            binding = CoreAuthorWorkspace(workspace, "issue", "FIX-1", "a" * 64, "free", commit, preimages)
            source = TrialAuthorSource(commit, preimages)
            changes = tuple(TrialAuthorPostimage(name, digest, b"after") for name, digest in preimages)
            native_replace = os.replace

            def fail_second(src, target, **kwargs):
                if target == "b.md":
                    raise OSError("synthetic interrupted adoption")
                return native_replace(src, target, **kwargs)

            with patch("uif.stokowski_trial_core_binding.os.replace", side_effect=fail_second):
                with self.assertRaisesRegex(OSError, "interrupted adoption"):
                    adopt_core_trial_postimages(binding, source, changes, os.getuid())
            self.assertEqual((workspace / "a.md").read_bytes(), b"after")
            self.assertEqual((workspace / "b.md").read_bytes(), b"before")
            with self.assertRaisesRegex(Unavailable, "reconcile the original"):
                _verify_core_preimages(workspace, dict(preimages))
