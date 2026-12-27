#!/usr/bin/python3 -I
"""Exercise the local patch boundary against a disposable Git remote."""
from contextlib import chdir
from pathlib import Path
import runpy
from unittest.mock import patch
import tempfile
import unittest

commands = runpy.run_path(str(Path(__file__).resolve().parents[2] / "tools/delivery/local/opencode"))
scope = commands["patch_scope"]
commit = commands["commit_patch"]
git = commands["git"]


class ScopedPatchTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        # The publisher sandbox has no passwd database for Path.home().
        self.home = root / "home"
        self.home.mkdir()
        self.source = root / "source"
        self.work = root / "UIF-1"
        git("init", "-q", "-b", "develop", str(self.source))
        with chdir(self.source):
            git("config", "user.name", "Test")
            git("config", "user.email", "test@example.invalid")
            Path("docs").mkdir()
            Path("docs/example.md").write_text("before\n")
            Path("src/uif").mkdir(parents=True)
            Path("tests").mkdir()
            Path("src/uif/example.py").write_text("value = 1\n")
            Path("tests/test_example.py").write_text("assert value == 1\n")
            git("add", "docs/example.md", "src", "tests")
            git("commit", "-qm", "base")
        git("clone", "-q", str(self.source), str(self.work))
        self.enterContext(chdir(self.work))
        git("config", "user.name", "Test")
        git("config", "user.email", "test@example.invalid")
        git("switch", "-qc", "feature/uif-1-edit")
        self.base = git("rev-parse", "HEAD")
        # Keep all Git operations on the fixture, presenting the expected fetch URL.
        def local_git(*args):
            if args == ("remote", "get-url", "--all", "origin"):
                return "https://github.com/maldous/uif.git"
            if args[0] == "fetch" and args[-2] == "https://github.com/maldous/uif.git":
                return git(*args[:-2], "origin", args[-1])
            return git(*args)

        self.enterContext(patch.dict(scope.__globals__, git=local_git,
                                     push_destination=lambda origin: str(self.source)))
        self.scope = scope(self.work)

    def test_native_scope_requires_exact_complete_launcher_context_and_git_root(self):
        import os
        helper=commands["native_scope"]
        root=self.source.parent/"local-inference"
        import hashlib
        uid="11111111-1111-4111-8111-111111111111"
        issue_root=root/"workspaces/issues"/hashlib.sha256(uid.encode()).hexdigest()
        work=issue_root/"worktrees/UIF-1"
        origin="https://github.com/maldous/uif.git"
        branch="feature/uif-1-test"
        native=dict(KEY="uif",ISSUE_ID=uid,
                    TEAM_ID="53f584e7-70a1-4b1e-b982-b815210e47d4",
                    PROJECT_ID="ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0",
                    REPOSITORY=origin,STAGING=str(root/"outgoing.git"),BASE="develop",
                    RUN_ID="run-abcd",BRANCH=branch,ROOT=str(root/"workspaces"),ISSUE_ROOT=str(issue_root))
        env={"ITERVOX_ROUTE_"+k:v for k,v in native.items()}
        route={"team":native["TEAM_ID"],"project":native["PROJECT_ID"],
               "repository":origin,"base":native["BASE"],"root":native["ROOT"],
               "staging":native["STAGING"]}
        with patch.dict(helper.__globals__, ROOT=root,ROUTE=route,
                        git=lambda *args:str(issue_root/".bare")):
            with patch.dict(os.environ,{},clear=True):
                self.assertFalse(helper(work,origin,branch))
            with patch.dict(os.environ,env,clear=True):
                self.assertTrue(helper(work,origin,branch))
            for key in native:
                bad=dict(env)
                del bad["ITERVOX_ROUTE_"+key]
                with self.subTest(key=key),patch.dict(os.environ,bad,clear=True),self.assertRaises(SystemExit):
                    helper(work,origin,branch)
            for key in ("TEAM_ID","PROJECT_ID","BRANCH","STAGING","ROOT","ISSUE_ROOT","REPOSITORY","BASE","ISSUE_ID","RUN_ID"):
                bad=dict(env,**{"ITERVOX_ROUTE_"+key:"foreign"})
                with self.subTest(key=key),patch.dict(os.environ,bad,clear=True),self.assertRaises(SystemExit):
                    helper(work,origin,branch)
            with patch.dict(os.environ,env,clear=True),self.assertRaises(SystemExit):
                helper(root/"foreign/UIF-1",origin,branch)

    def test_native_commit_path_never_reads_or_pushes_staging(self):
        helper=commands["native_scope"]
        observed=[]
        original_git=scope.__globals__["git"]
        def routed_git(*args):
            observed.append(args)
            return original_git(*args)
        with patch.dict(scope.__globals__,native_scope=lambda *args:True,git=routed_git,
                        push_destination=lambda *_:self.fail("native stage access")):
            self.assertEqual(scope(self.work),self.scope)
            Path("docs/example.md").write_text("native candidate")
            commit(self.work,self.scope)
        self.assertTrue(observed)
        self.assertFalse(any(args[0] in {"push","fetch","ls-remote"} or "--push" in args for args in observed))

    def test_native_archived_handoff_is_not_a_source_change(self):
        import hashlib, json, os
        name=".itervox/handoff/2020-01-02T03-04-05.678Z_fixture-profile.md"
        f=Path(name)
        f.parent.mkdir(parents=True)
        for parent in (Path(".itervox"), f.parent): parent.chmod(0o700)
        f.write_text("native original handoff")
        f.chmod(0o600)
        digest=hashlib.sha256(f.read_bytes()).hexdigest()
        env={"HOME":str(self.home),"ITERVOX_ROUTE_KEY":"anqr-general","ITERVOX_NATIVE_HANDOFF_METADATA":json.dumps({name:digest})}
        with patch.dict(os.environ,env,clear=True):
            files=commands["patch_files"]
            self.assertEqual(files(self.work),{})
            Path("docs/example.md").write_text("resumed source")
            self.assertEqual(files(self.work),{"docs/example.md":b"resumed source"})
            f.write_text("different")
            with self.assertRaisesRegex(SystemExit,"out-of-scope path"): files(self.work)
            f.write_text("native original handoff")
            f.chmod(0o644)
            with self.assertRaisesRegex(SystemExit,"out-of-scope path"): files(self.work)
            f.chmod(0o600)
            with patch("os.getuid",return_value=os.getuid()+1):
                self.assertFalse(commands["native_handoff_metadata"](self.work,"?? "+name))
            linked=Path("linked-fixture")
            linked.hardlink_to(f)
            with self.assertRaisesRegex(SystemExit,"out-of-scope path"): files(self.work)
            linked.unlink()
            f.rename(linked)
            f.symlink_to(linked.resolve())
            with self.assertRaisesRegex(SystemExit,"out-of-scope path"): files(self.work)
            f.unlink(); linked.rename(f)
            with patch.dict(os.environ,{"ITERVOX_NATIVE_HANDOFF_METADATA":'{"'+name+'":"'+digest+'","'+name+'":"'+digest+'"}'}), self.assertRaisesRegex(SystemExit,"out-of-scope path"): files(self.work)
            Path(".itervox/foreign.md").write_text("unapproved")
            with self.assertRaisesRegex(SystemExit,"out-of-scope path"): files(self.work)
            Path(".itervox/foreign.md").unlink()
            git("add",name)
            with self.assertRaisesRegex(SystemExit,"out-of-scope patch"): files(self.work)
        git("reset","--",name)
        with patch.dict(os.environ,{"HOME":str(self.home)},clear=True), self.assertRaisesRegex(SystemExit,"out-of-scope path"):
            commands["patch_files"](self.work)

    def test_native_handoff_metadata_is_not_forwarded_to_model_environment(self):
        import ast
        tree=ast.parse((Path(__file__).resolve().parents[2]/"tools/delivery/local/opencode").read_text())
        main=next(node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name=="main")
        env_assignments=[n for n in ast.walk(main) if isinstance(n,ast.Assign)
                         and any(isinstance(x,ast.Name) and x.id=="env" for x in n.targets)]
        self.assertEqual(len(env_assignments),1)
        call=env_assignments[0].value
        self.assertIsInstance(call,ast.Call)
        self.assertIsInstance(call.func,ast.Name)
        self.assertEqual(call.func.id,"dict")
        self.assertEqual({x.arg for x in call.keywords},{"PATH","HOME","LANG","OPENCODE_DISABLE_PROJECT_CONFIG",
                         "OPENCODE_DISABLE_AUTOUPDATE","OPENCODE_DISABLE_MODELS_FETCH"})
        self.assertFalse(call.args)
        self.assertNotIn("ITERVOX_NATIVE_HANDOFF_METADATA",ast.unparse(main))

    def test_native_commit_uses_only_run_owned_shim(self):
        import os
        from unittest.mock import Mock
        shim=self.source.parent/"itervox-guardrails-fixture/bin/git"
        shim.parent.mkdir(parents=True)
        shim.write_text("#!/bin/sh\n# itervox-guardrail-shim\n")
        shim.chmod(0o700)
        invoke=Mock(return_value=b"")
        with patch.dict(os.environ,{"HOME":str(self.home),"ITERVOX_ROUTE_KEY":"uif"},clear=True), \
            patch("shutil.which",return_value=str(shim)),patch("subprocess.check_output",invoke):
            commands["git_bytes"]("commit","-m","source")
        argv=invoke.call_args.args[0]
        self.assertEqual(argv[0],str(shim))
        self.assertEqual(argv[1:3],["--literal-pathspecs","commit"])
        self.assertNotIn("ITERVOX_ROUTE_KEY",invoke.call_args.kwargs["env"])
        with patch.dict(os.environ,{"HOME":str(self.home),"ITERVOX_ROUTE_KEY":"uif"},clear=True), \
            patch("shutil.which",return_value="/usr/bin/git"),self.assertRaises(SystemExit):
            commands["git_bytes"]("commit","-m","source")

    def test_quota_retry_only_accepts_original_unpublished_edits_once(self):
        import io
        import json

        prepare = commands["retry_input"]
        marker = self.source.parent / "workspace.quota"
        task = b"UIF-RETRY 11111111-1111-4111-8111-111111111111 UIF-1 revision feature/uif-1-edit 0\nEdit"
        retry = task.replace(b" 0\n", b" 1\n")
        body, record = prepare(self.work, self.scope, marker, task, False)
        self.assertEqual(body, b"Edit")
        Path("docs/example.md").write_text("partial\n")
        extra = Path("docs/notes.md")
        extra.write_text("new\n")
        quota = []
        events = [dict(type="step_start"), dict(type="error", error=dict(type="provider.quota", status=429))]
        with patch("sys.stdout", io.TextIOWrapper(io.BytesIO())):
            lines = [json.dumps(dict(event, sessionID="ses_original")).encode() for event in events]
            self.assertFalse(commands["finished"](lines, quota=quota))
        record(*quota)
        self.assertEqual(git("rev-parse", "HEAD"), self.base)
        self.assertEqual(git("diff", "--cached", "--name-only"), "")
        for other in (task, retry.replace(b"Edit", b"Other"), retry.replace(b"revision", b"changed")):
            with self.assertRaises(SystemExit):
                prepare(self.work, self.scope, marker, other, False)
        extra.write_text("changed\n")
        with self.assertRaises(SystemExit):
            prepare(self.work, self.scope, marker, retry, False)
        extra.write_text("new\n")
        self.assertEqual(prepare(self.work, self.scope, marker, retry, False)[0], body)
        with self.assertRaises(SystemExit):
            prepare(self.work, self.scope, marker, retry, False)
        Path("docs/example.md").write_text("complete\n")
        commit(self.work, self.scope)
        self.assertEqual(git("rev-parse", "HEAD^"), self.base)
        self.assertEqual(git("show", "HEAD:docs/notes.md"), "new")

    def test_one_commit_no_replay_or_push(self):
        Path("docs/example.md").write_text("after\n")
        commit(self.work, self.scope)
        with self.assertRaises(SystemExit):
            commit(self.work, self.scope)
        self.assertEqual(git("rev-list", "--count", self.base + "..HEAD"), "1")
        self.assertEqual(git("ls-remote", "--heads", "origin", "feature/uif-1-edit"), "")

    def test_related_source_and_test_in_one_private_commit(self):
        Path("src/uif/example.py").write_text("value = 2\n")
        Path("tests/test_example.py").write_text("assert value == 2\n")
        commit(self.work, self.scope)
        self.assertEqual(git("rev-parse", "HEAD^"), self.base)
        self.assertEqual(git("show", "HEAD:src/uif/example.py"), "value = 2")
        self.assertEqual(git("show", "HEAD:tests/test_example.py"), "assert value == 2")
        self.assertEqual(git("ls-remote", "--heads", "origin", "feature/uif-1-edit"), "")

    def test_mode_change_keeps_whole_patch_uncommitted(self):
        Path("src/uif/example.py").chmod(0o755)
        Path("tests/test_example.py").write_text("assert value == 3\n")
        with self.assertRaises(SystemExit):
            commit(self.work, self.scope)
        self.assertEqual(git("rev-parse", "HEAD"), self.base)

    def test_clean_report_leaves_no_commit_or_stage(self):
        commit(self.work, self.scope)
        self.assertEqual(git("rev-parse", "HEAD"), self.base)
        self.assertEqual(git("ls-remote", "--heads", "origin", self.scope[1]), "")
        git("push", "-q", "origin", self.scope[1])
        with self.assertRaisesRegex(SystemExit, "existing staged branch"):
            commit(self.work, self.scope)

    def test_add_delete_and_modify_ordinary_text(self):
        Path("docs/example.md").unlink()
        Path("src/uif/new module.v2.ts").write_text("export const value = 3;")
        Path("tests/fixture.json").write_text("{}\n")
        Path("src/uif/example.py").write_text("value = 3")
        commit(self.work, self.scope)
        self.assertEqual(git("log", "-1", "--format=%s"), "UIF-1 Update related files")
        self.assertEqual(git("show", "HEAD:src/uif/new module.v2.ts"), "export const value = 3;")
        self.assertEqual(git("show", "HEAD:tests/fixture.json"), "{}")
        self.assertEqual(git("ls-tree", "HEAD", "--", "docs/example.md"), "")
        self.assertEqual(git("status", "--porcelain"), "")

    def test_exact_document_authority_binds_one_regular_file_before_and_after_stage(self):
        import hashlib
        guard = commands["exact_document_guard"]
        before = Path("docs/example.md").read_bytes()
        after = b"precise replacement\n"
        route = {
            "source_authority": {
                "ordinary_source": True,
                "evidence_only": False,
                "paths": ["docs/example.md"],
                "exact_document": "v1:" + hashlib.sha256(before).hexdigest()
                + ":" + hashlib.sha256(after).hexdigest(),
            },
            # A real route may authorize a directory; exact_document must not
            # turn that into an authority root for this selected original.
            "source_paths": [], "source_roots": ["docs"],
            "editable_files": ("docs/example.md",), "editable_roots": [],
        }
        Path("docs/example.md").write_bytes(after)
        with patch.dict(guard.__globals__, ROUTE=route):
            guard(self.work, self.base)
            git("add", "docs/example.md")
            tree = git("write-tree")
            guard(self.work, self.base, tree)
            git("commit", "-qm", "Replace the approved passage")
            guard(self.work, self.base, git("rev-parse", "HEAD"))

    def test_exact_document_authority_refuses_malformed_scope_drift_and_mode_change(self):
        import hashlib
        guard = commands["exact_document_guard"]
        before = Path("docs/example.md").read_bytes()
        after = b"precise replacement\n"

        def route(**authority_changes):
            authority = {
                "ordinary_source": True,
                "evidence_only": False,
                "paths": ["docs/example.md"],
                "exact_document": "v1:" + hashlib.sha256(before).hexdigest()
                + ":" + hashlib.sha256(after).hexdigest(),
            }
            authority.update(authority_changes)
            return {"source_authority": authority, "source_paths": [],
                    "source_roots": ["docs"], "editable_files": ("docs/example.md",),
                    "editable_roots": []}

        Path("docs/example.md").write_bytes(after)
        with patch.dict(guard.__globals__, ROUTE=route(exact_document="v1:" + "A" * 64 + ":" + "b" * 64)):
            with self.assertRaises(SystemExit):
                guard(self.work, self.base)
        with patch.dict(guard.__globals__, ROUTE=route(roots=["docs"])):
            with self.assertRaises(SystemExit):
                guard(self.work, self.base)
        Path("docs/extra.md").write_text("unrelated\n")
        with patch.dict(guard.__globals__, ROUTE=route()):
            with self.assertRaises(SystemExit):
                guard(self.work, self.base)
        Path("docs/extra.md").unlink()
        Path("docs/example.md").chmod(0o755)
        with patch.dict(guard.__globals__, ROUTE=route()):
            with self.assertRaises(SystemExit):
                guard(self.work, self.base)

    def test_exact_document_metadata_is_optional_but_explicit_null_is_rejected(self):
        import hashlib
        import json
        import os
        owner = commands["owner_bound_paths"]
        uid = "11111111-1111-4111-8111-111111111111"
        route = {"issue_scopes": {}, "editable_roots": [], "route_key": "fixture",
                 "source_owner_id": "22222222-2222-4222-8222-222222222222",
                 "source_paths": ["docs/example.md"], "source_roots": ["docs"],
                 "source_evidence_only": False, "reviewer_profile": "",
                 "source_explicit_repository": False, "ordinary_public": True,
                 "team": "33333333-3333-4333-8333-333333333333",
                 "project": "44444444-4444-4444-8444-444444444444",
                 "repository": "https://github.com/maldous/uif.git"}
        authority = {"owner_id": route["source_owner_id"], "issue_id": uid,
                     "team_id": route["team"], "project_id": route["project"],
                     "repository": route["repository"], "public": True,
                     "ordinary_source": True, "description_sha256": "0" * 64,
                     "paths": ["docs/example.md"],
                     "exact_document": "v1:" + "1" * 64 + ":" + "2" * 64}
        env = {"ITERVOX_ROUTE_KEY": "fixture", "ITERVOX_ROUTE_SOURCE_AUTHORITY": json.dumps(authority)}
        with patch.dict(os.environ, env, clear=True):
            self.assertEqual(owner(route, uid), authority)
        authority["exact_document"] = None
        with patch.dict(os.environ, {**env, "ITERVOX_ROUTE_SOURCE_AUTHORITY": json.dumps(authority)}, clear=True):
            with self.assertRaises(SystemExit):
                owner(route, uid)

    def test_ordinary_authority_without_exact_document_keeps_existing_behavior(self):
        guard = commands["exact_document_guard"]
        Path("docs/example.md").write_text("ordinary continuation\n")
        route = {"source_authority": {"ordinary_source": True, "paths": ["docs/example.md"]},
                 "source_paths": [], "source_roots": ["docs"],
                 "editable_files": ("docs/example.md",), "editable_roots": []}
        with patch.dict(guard.__globals__, ROUTE=route):
            self.assertIsNone(guard(self.work, self.base))

    def test_resume_amends_only_private_tip(self):
        Path("docs/example.md").write_text("one\n")
        commit(self.work, self.scope)
        first = git("rev-parse", "HEAD")
        with self.assertRaises(SystemExit):
            scope(self.work)
        active = scope(self.work, resume=True)
        commit(self.work, active)
        self.assertEqual(git("rev-parse", "HEAD"), first)
        Path("tests/second.txt").write_text("two\n")
        commit(self.work, active)
        self.assertEqual(git("rev-parse", "HEAD^"), self.base)
        self.assertEqual(git("show", "HEAD:docs/example.md"), "one")
        self.assertEqual(git("show", "HEAD:tests/second.txt"), "two")
        with self.assertRaises(SystemExit):
            commit(self.work, active)
        git("push", "-q", "origin", self.scope[1])
        with self.assertRaisesRegex(SystemExit, "existing staged branch"):
            scope(self.work, resume=True)

    def test_resume_refuses_foreign_tip(self):
        Path("docs/example.md").write_text("one\n")
        git("commit", "-qam", "unrelated work")
        with self.assertRaises(SystemExit):
            scope(self.work, resume=True)
        git("commit", "--amend", "-qm", "UIF-1 Update related files",
            "--author", "Other <other@example.invalid>")
        with self.assertRaises(SystemExit):
            scope(self.work, resume=True)

    def test_resume_keeps_parent_across_disjoint_merge(self):
        Path("docs/example.md").write_text("one\n")
        commit(self.work, self.scope)
        with chdir(self.source):
            Path("tests/test_example.py").write_text("assert value > 0\n")
            git("commit", "-qam", "concurrent change")
        active = scope(self.work, resume=True)
        self.assertEqual(active[0], self.base)
        Path("docs/example.md").write_text("corrected\n")
        commit(self.work, active)
        self.assertEqual(git("rev-parse", "HEAD^"), self.base)

    def test_resume_refuses_new_overlap_before_amendment(self):
        Path("docs/example.md").write_text("one\n")
        commit(self.work, self.scope)
        active = scope(self.work, resume=True)
        with chdir(self.source):
            Path("tests/test_example.py").write_text("assert value > 0\n")
            git("commit", "-qam", "concurrent test change")
        pending = Path("tests/test_example.py")
        pending.write_text("assert value != 0\n")
        with self.assertRaisesRegex(SystemExit, "overlapping changes"):
            commit(self.work, active)
        self.assertEqual(git("rev-parse", "HEAD"), active[3])
        self.assertEqual(git("rev-parse", "HEAD^"), self.base)
        self.assertEqual(git("diff", "--cached", "--name-only"), "")
        self.assertEqual(pending.read_text(), "assert value != 0\n")

    def test_resume_refuses_changed_upstream(self):
        Path("docs/example.md").write_text("one\n")
        commit(self.work, self.scope)
        with chdir(self.source):
            Path("docs/example.md").write_text("other edit\n")
            git("commit", "-qam", "overlapping change")
        with self.assertRaises(SystemExit):
            scope(self.work, resume=True)

    def test_commit_patch_handles_advance_first_observed_by_shim(self):
        commit = commands["commit_patch"]
        local_git = commit.__globals__["git"]
        route = {"base": "develop", "source_roots": ["docs"],
                 "source_authority": {"issue_id": "fixture", "paths": ["docs/example.md"]},
                 "editable_files": ("docs/example.md",), "editable_roots": []}
        Path("docs/example.md").write_text("candidate\n")
        with chdir(self.source):
            Path("tests/test_example.py").write_text("assert value > 0\n")
            git("commit", "-qam", "independent change")
            upstream = git("rev-parse", "HEAD")

        def guarded_git(*args):
            if args[0] == "commit":
                self.assertEqual(git("rev-parse", "origin/develop"), self.base)
                git("fetch", "-q", "origin", "develop")
                git("merge", "--ff-only", upstream)
            return local_git(*args)

        with patch.dict(commit.__globals__, ROUTE=route, git=guarded_git,
                        patch_scope=lambda *a, **kw: self.scope,
                        owner_bound_paths=lambda route, uid: route["source_authority"]):
            commit(self.work, self.scope)
        self.assertEqual(git("rev-parse", "HEAD^"), upstream)
        self.assertEqual(git("diff", "--name-only", upstream, "HEAD"), "docs/example.md")

    def test_disjoint_guarded_fast_forward_preserves_patch_and_refuses_touch_revert(self):
        """The incumbent guarded fast-forward produces one current-parent tip."""
        before = commands["disjoint_advance_before_commit"]
        after = commands["verify_disjoint_advance_after_commit"]
        authority = {"owner_id": "owner", "issue_id": "fixture", "paths": ["docs/example.md"]}
        Path("docs/example.md").write_text("candidate\n")
        git("add", "docs/example.md")
        tree = git("write-tree")
        with chdir(self.source):
            Path("tests/test_example.py").write_text("assert value > 0\n")
            git("add", "tests/test_example.py")
            git("commit", "-qm", "disjoint advance")
        git("fetch", "-q", "origin", "develop")
        current = git("rev-parse", "refs/remotes/origin/develop")
        route = {"base": "develop", "source_authority": authority, "editable_files": (), "editable_roots": ["docs"]}
        with patch.dict(before.__globals__, ROUTE=route,
                        owner_bound_paths=lambda route, uid: route["source_authority"]):
            result = before(self.work, self.scope, tree)
        self.assertEqual(result["current"], current)
        self.assertEqual(result["patch"], commands["staged_patch"](self.base))
        # This is the exact incumbent RefreshBase shape: fast-forward only,
        # retaining the already staged disjoint candidate without a rebase.
        git("merge", "--ff-only", "refs/remotes/origin/develop")
        git("commit", "-qm", "UIF-1 Update related files")
        with patch.dict(after.__globals__, ROUTE=route,
                        owner_bound_paths=lambda route, uid: route["source_authority"]):
            after(self.scope, tree, result)

        # A later touch followed by a revert is still history overlap, even
        # though the net tree no longer changes the candidate path.
        git("reset", "--hard", self.base)
        Path("docs/example.md").write_text("candidate\n")
        git("add", "docs/example.md")
        tree = git("write-tree")
        Path(".itervox").mkdir()
        (Path(".itervox") / "handoff").write_text("unrelated native state\n")
        with patch.dict(before.__globals__, ROUTE=route,
                        owner_bound_paths=lambda route, uid: route["source_authority"]):
            with self.assertRaisesRegex(SystemExit, "dirty native metadata"):
                before(self.work, self.scope, tree)
        (Path(".itervox") / "handoff").unlink()
        Path(".itervox").rmdir()
        with chdir(self.source):
            Path("docs/example.md").write_text("temporary upstream touch\n")
            git("commit", "-am", "touch candidate path")
            Path("docs/example.md").write_text("before\n")
            git("commit", "-am", "revert candidate path")
        git("fetch", "-q", "origin", "develop")
        with patch.dict(before.__globals__, ROUTE=route,
                        owner_bound_paths=lambda route, uid: route["source_authority"]):
            with self.assertRaisesRegex(SystemExit, "source path was touched"):
                before(self.work, self.scope, tree)

    def test_resume_refuses_published_tip_even_without_private_stage(self):
        Path("docs/example.md").write_text("one\n")
        commit(self.work, self.scope)
        git("push", "-q", "origin", self.scope[1])
        stage = self.work.parent / "private.git"
        git("init", "-q", "--bare", str(stage))
        git("remote", "set-url", "--push", "origin", str(stage))
        with patch.dict(scope.__globals__, push_destination=lambda origin: str(stage)):
            with self.assertRaisesRegex(SystemExit, "published branch"):
                scope(self.work, resume=True)

    def test_resume_checks_entire_tree(self):
        Path("outside.md").write_text("outside\n")
        git("add", "outside.md")
        git("commit", "-qm", "UIF-1 Update related files")
        with self.assertRaisesRegex(SystemExit, "out-of-scope path"):
            scope(self.work, resume=True)

    def test_reject_sensitive_paths(self):
        for name in ("tests/.env", "docs/AGENTS.md", "src/uif/private.key",
                     "tests/credentials.json", "docs/bad\nname"):
            with self.subTest(name=name):
                path = Path(name)
                path.write_text("example\n")
                with self.assertRaises(SystemExit):
                    commit(self.work, self.scope)
                path.unlink()
        self.assertEqual(git("rev-parse", "HEAD"), self.base)

    def test_reject_binary(self):
        Path("docs/example.md").write_bytes(b"changed\0\n")
        with self.assertRaises(SystemExit):
            commit(self.work, self.scope)
        self.assertEqual(git("rev-parse", "HEAD"), self.base)

    def test_refuse_extra_file(self):
        Path("docs/example.md").write_text("after\n")
        Path("unexpected").touch()
        with self.assertRaises(SystemExit):
            commit(self.work, self.scope)

    def test_wrong_issue_branch(self):
        git("switch", "-qc", "feature/uif-10-edit")
        with self.assertRaises(SystemExit):
            scope(self.work)

    def test_changed_base(self):
        with chdir(self.source):
            git("commit", "-q", "--allow-empty", "-m", "concurrent change")
        with self.assertRaises(SystemExit):
            scope(self.work)

    def test_private_push_destination(self):
        destination = commands["push_destination"]
        origin = "https://github.com/maldous/uif.git"
        root = self.work.parent
        stage = root / "outgoing.git"
        route={"repository":origin,"staging":str(stage)}
        with patch.dict(destination.__globals__, ROOT=root,ROUTE=route):
            with self.assertRaises(SystemExit):
                destination(str(self.source))
            git("init", "-q", "--bare", str(stage))
            stage.chmod(0o700)
            self.assertEqual(destination(origin), str(stage))
            with self.assertRaises(SystemExit):
                destination("https://github.com/other/uif.git")
            with patch("os.getuid", return_value=stage.stat().st_uid + 1):
                with self.assertRaises(SystemExit):
                    destination(origin)
            stage.chmod(0o750)
            with self.assertRaises(SystemExit):
                destination(origin)
            stage.chmod(0o700)
            git("--git-dir", str(stage), "config", "core.bare", "false")
            with self.assertRaises(SystemExit):
                destination(origin)
            git("--git-dir", str(stage), "config", "core.bare", "true")
            moved = stage.rename(root / "moved.git")
            stage.symlink_to(moved, target_is_directory=True)
            with self.assertRaises(SystemExit):
                destination(origin)

    def test_different_push_destination(self):
        git("remote", "set-url", "--push", "origin", "file:///unexpected")
        with self.assertRaises(SystemExit):
            scope(self.work)

    def test_outside_docs(self):
        Path("other.md").write_text("other\n")
        with self.assertRaises(SystemExit):
            commit(self.work, self.scope)

    def test_focused_regression_two_issues_quota_receipt(self):
        """Focused regression for two issues in distinct worktrees/branches.

        Issue UIF-1 has an interrupted unpublished edit and quota receipt on disk.
        Issue UIF-2 completes its own private commit in a separate worktree/branch.
        Verify that:
          - retry_input accepts the matching retry once for UIF-1 and refuses a duplicate.
          - UIF-2 does not inherit UIF-1's files or publish a shared branch.
          - Neither workspace receives the other's edit.
        Reuse the disposable Git fixture (local_git) and actual retry_input helpers.
        """
        import io
        import json

        prepare = commands["retry_input"]

        # --- Issue UIF-1 (original workspace) ---
        marker1 = self.source.parent / "workspace.quota"
        task1 = b"UIF-RETRY 11111111-1111-4111-8111-111111111111 UIF-1 revision feature/uif-1-edit 0\nEdit"
        retry1 = task1.replace(b" 0\n", b" 1\n")
        body1, record = prepare(self.work, self.scope, marker1, task1, False)
        self.assertEqual(body1, b"Edit")
        extra1 = Path("docs/notes.md")
        extra1.write_text("new\n")
        quota = []
        events = [dict(type="step_start"), dict(type="error", error=dict(type="provider.quota", status=429))]
        with patch("sys.stdout", io.TextIOWrapper(io.BytesIO())):
            lines = [json.dumps(dict(event, sessionID="ses_original")).encode() for event in events]
            self.assertFalse(commands["finished"](lines, quota=quota))
        record(*quota)
        self.assertEqual(git("rev-parse", "HEAD"), self.base)

        # --- Issue UIF-2 (distinct worktree/branch) ---
        work2 = self.source.parent / "UIF-2"
        git("clone", "-q", str(self.source), str(work2))
        with chdir(work2):
            git("config", "user.name", "Test")
            git("config", "user.email", "test@example.invalid")
            git("switch", "-qc", "feature/uif-2-edit")
            scope2 = scope(work2)
            marker2 = work2.parent / "workspace2.quota"
            task2 = b"UIF-RETRY 11111111-1111-4111-8111-111111111112 UIF-2 revision feature/uif-2-edit 0\nEdit"
            body2, _ = prepare(work2, scope2, marker2, task2, False)
            self.assertEqual(body2, b"Edit")
            Path("docs/second.md").write_text("second\n")
            commit(work2, scope2)
            self.assertEqual(git("rev-parse", "HEAD^"), self.base)
            self.assertEqual(git("show", "HEAD:docs/second.md"), "second")
        # Neither issue publishes a branch on the shared remote.
        for branch in ("feature/uif-1-edit", "feature/uif-2-edit"):
            self.assertEqual(git("ls-remote", "--heads", "origin", branch), "")
        # UIF-1 must not receive UIF-2's edit.
        self.assertFalse((self.work / "docs" / "second.md").exists())
        # UIF-2 must not receive UIF-1's notes edit.
        self.assertFalse((work2 / "docs" / "notes.md").exists())
        # A retry for UIF-2 must be refused in UIF-1's workspace.
        task2_refused = b"UIF-RETRY 11111111-1111-4111-8111-111111111112 UIF-2 revision feature/uif-2-edit 0\nEdit"
        with self.assertRaises(SystemExit):
            prepare(self.work, self.scope, marker1, task2_refused, False)
        # Reopen UIF-1's original receipt from disk.
        receipt = json.loads(marker1.read_bytes())
        self.assertEqual(receipt["next"], 1)
        self.assertEqual(receipt["session"], "ses_original")
        # Accept the matching retry once.
        self.assertEqual(prepare(self.work, self.scope, marker1, retry1, False)[0], body1)
        # Duplicate use is refused.
        with self.assertRaises(SystemExit):
            prepare(self.work, self.scope, marker1, retry1, False)


    def test_competing_processes_single_ownership(self):
        """Verify one-time retry after the original lock holder exits abruptly.

        Requirements (UIF-1473, UIF-1565):
          - reserve_workspace's lock must block a competitor while held.
          - the original child must write the interruption marker and then exit
            abruptly (simulate crash) before consuming the retry.
          - a fresh process with the wrong attempt number or changed task digest
            must be refused without consuming the marker.
          - the matching retry must recover the same work exactly once and refuse
            a duplicate.
          - preserve both tracked and untracked edits.

        Use only synthetic inputs; avoid native sessions/network.
        """
        import json
        import multiprocessing
        import os
        from contextlib import ExitStack

        prepare = commands["retry_input"]
        reserve = commands["reserve_workspace"]

        marker = self.source.parent / "workspace.quota"
        task = b"UIF-RETRY 11111111-1111-4111-8111-111111111111 UIF-1 revision feature/uif-1-edit 0\nEdit"
        retry = task.replace(b" 0\n", b" 1\n")

        body = b"Edit"
        ctx = multiprocessing.get_context("fork")
        parent, child = ctx.Pipe()

        def holder():
            parent.close()
            with ExitStack() as locks:
                reserve(locks)
                seen, record = prepare(self.work, self.scope, marker, task, False)
                if seen != body:
                    os._exit(2)
                Path("docs/example.md").write_text("partial\n")
                Path("docs/notes.md").write_text("new\n")
                record("ses_original")
                child.send_bytes(b"ready")
                if child.poll(10) and child.recv_bytes() == b"exit":
                    os._exit(3)  # Do not run cleanup; simulate abrupt termination.
                os._exit(2)

        process = ctx.Process(target=holder)
        process.start()
        child.close()
        try:
            self.assertTrue(parent.poll(10), "holder did not signal readiness")
            self.assertEqual(parent.recv_bytes(), b"ready")
            self.assertTrue(marker.is_file())

            def contender():
                parent.close()
                try:
                    with ExitStack() as locks:
                        reserve(locks)
                    os._exit(0)
                except BlockingIOError:
                    os._exit(1)
                except BaseException:
                    os._exit(2)

            competitor = ctx.Process(target=contender)
            competitor.start()
            competitor.join(10)
            if competitor.is_alive():
                competitor.kill()
                competitor.join(10)
                self.fail("contender did not exit")
            self.assertEqual(competitor.exitcode, 1)
            parent.send_bytes(b"exit")
            process.join(10)
            self.assertFalse(process.is_alive(), "holder did not exit")
            self.assertEqual(process.exitcode, 3)
        finally:
            parent.close()
            if process.is_alive():
                process.kill()
            process.join(10)

        # A fresh acquisition succeeds after the holder's abrupt exit.
        with ExitStack() as locks:
            reserve(locks)

        # Wrong attempt number must be refused and must not consume the marker.
        with self.assertRaisesRegex(SystemExit, "changed quota attempt"):
            prepare(self.work, self.scope, marker, task, False)
        self.assertTrue(marker.is_file())

        # Changed task digest (different prompt body) must be refused and must not consume the marker.
        retry_changed = retry.replace(b"Edit", b"Other")
        with self.assertRaisesRegex(SystemExit, "changed quota attempt"):
            prepare(self.work, self.scope, marker, retry_changed, False)
        self.assertTrue(marker.is_file())

        # The matching retry recovers the body exactly once.
        recovered = prepare(self.work, self.scope, marker, retry, False)[0]
        self.assertEqual(recovered, body)
        self.assertFalse(marker.is_file())
        self.assertTrue(marker.with_suffix(".ses_original.used").is_file())

        # A duplicate retry must be refused and must not recreate the receipt.
        with self.assertRaisesRegex(SystemExit, "unverified edits"):
            prepare(self.work, self.scope, marker, retry, False)
        self.assertFalse(marker.is_file())

        # The interrupted edits (tracked + untracked) are preserved.
        self.assertEqual(git("rev-parse", "HEAD"), self.base)
        self.assertEqual(Path("docs/example.md").read_text(), "partial\n")
        self.assertEqual(Path("docs/notes.md").read_text(), "new\n")
        self.assertEqual(git("diff", "--cached", "--name-only"), "")

        # Assert the marker contents (for refusal correctness) were for attempt=1.
        receipt_used = marker.with_suffix(".ses_original.used")
        self.assertTrue(receipt_used.is_file())
        receipt = json.loads(receipt_used.read_bytes())
        self.assertEqual(receipt["next"], 1)

    def test_finished_quota_receipt_requires_original_quota_429(self):
        import io
        import json

        def event(kind, session="ses_original", **fields):
            result = dict(type=kind, **fields)
            if session is not None:
                result["sessionID"] = session
            return result

        start = event("step_start")

        def quota_error(error_type="provider.quota", status=429, session="ses_original"):
            return event("error", session=session,
                         error=dict(type=error_type, status=status))

        cases = (
            ([start, quota_error()], ["ses_original"]),
            ([start, quota_error(session="ses_other")], []),
            ([start, quota_error(session=None)], []),
            ([start, event("step_finish", part={"reason": "stop"}), quota_error()], []),
            ([start, quota_error("provider.rate-limit", 429)], []),
            ([start, quota_error("provider.free-limit", 429)], []),
            ([start, quota_error("provider.quota", 503)], []),
        )
        for events, expected_quota in cases:
            with self.subTest(events=events):
                quota = []  # Each stream gets an isolated receipt list.
                lines = [json.dumps(item).encode() for item in events]
                with patch("sys.stdout", io.TextIOWrapper(io.BytesIO())):
                    self.assertFalse(commands["finished"](lines, quota=quota))
                self.assertEqual(quota, expected_quota)


class StreamTest(unittest.TestCase):

    def test_only_generated_handoff_is_adapted(self):
        adapt = commands["managed_prompt"]
        issue = b"Preserve this quote: Commit your work on the issue branch and end the run;"
        prefix = issue + b"\n\n## Operator Reply Channel\n\nKeep the operator channel."
        context = """

## Run Context

- run.timestamp: `2026-12-20T20-22-28.740Z`
- run.handoff_path: `.itervox/handoff/2026-12-20T20-22-28.740Z_agent.md`
- run.decisions_path: `.itervox/handoff/2026-12-20T20-22-28.740Z_agent.decisions.tsv`

Write your deliverable Markdown to `run.handoff_path` before exiting.
It will be visible to every subsequent agent on this branch as a prior handoff.

Log each significant decision as you make it: append one line to `run.decisions_path`
with four tab-separated fields — time (RFC 3339), the decision, why, and the alternative
you considered. Operators read these as the run's decision timeline.

## Publishing (patches only)

Do not run `git push`. Commit your work on the issue branch and end the run;""".encode()
        suffix = b"\n\n## Rules\n" + issue
        original = prefix + context + suffix
        result = adapt(original)
        self.assertTrue(result.startswith(prefix) and result.endswith(suffix))
        self.assertIn(b"Do not run `git push`.", result)
        self.assertIn(b"final text", result)
        self.assertNotIn(b".itervox/handoff", result)
        self.assertEqual(result.count(b"Commit your work"), 2)
        changed = original.replace(b"you considered.", b"you considered. Preserve this hold.")
        self.assertEqual(adapt(changed), changed)
        self.assertEqual(adapt(context), context)

    def test_resume_requires_requested_session(self):
        import io
        from unittest.mock import patch

        line = b'{"type":"step_finish","sessionID":"ses_original","part":{"reason":"stop"}}'
        with patch("sys.stdout", io.TextIOWrapper(io.BytesIO())) as output:
            self.assertFalse(commands["finished"]([line], "ses_other"))
            self.assertEqual(output.buffer.getvalue(), b"")
            self.assertTrue(commands["finished"]([line], "ses_original"))
            self.assertEqual(output.buffer.getvalue(), line)

    def test_only_complete_success(self):
        import io
        import json
        from unittest.mock import patch

        done = dict(type="step_finish", sessionID="s", part={"reason": "stop"})
        start = dict(type="step_start", sessionID="s")
        error = dict(type="error", sessionID="s")
        retry = dict(type="retry", sessionID="s", attempt=2, error={"type": "provider.rate-limit"})
        missed = dict(type="tool_use", sessionID="s", part={"state": {"status": "error"}})
        for events, expected in (([start, done], True), ([start], False),
                                 ([start, retry, done], True), ([start, retry], False),
                                 ([start, missed, start, done], True), ([start, missed], False),
                                 ([error, done], False), ([], False),
                                 ([start, dict(done, sessionID="b")], False),
                                 ([done, error], False)):
            lines = [json.dumps(event).encode() for event in events]
            with patch("sys.stdout", io.TextIOWrapper(io.BytesIO())):
                self.assertEqual(commands["finished"](lines), expected)
