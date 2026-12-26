import contextlib
import io
import hashlib
import base64
import subprocess
import tempfile
import json
from pathlib import Path
import runpy
from test_pilot_fixtures import with_archived_bindings
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent
VIEWER = '00000000-0000-0000-0000-000000000012'
HEAD = 'a' * 40


class ScopedProjectVerification(unittest.TestCase):
    def setUp(self):
        self.module = with_archived_bindings(runpy.run_path(str(ROOT / 'finish-document')))
        self.scope = self.module['_REGISTERED_SOURCES']
        self.verify = self.module['verify_scoped_project']

    def clients(self, selected):
        def linear(query, *, _timeout, id):
            self.assertEqual(query, self.module['_SCOPE_QUERY'])
            self.assertEqual(_timeout, 4)
            key, expected, project, _, _ = next(s for s in self.scope.values() if s[1] == id)
            return {'viewer': {'id': VIEWER}, 'issue': {'id': expected, 'identifier': key,
                    'team': {'id': self.module['_SCOPE_TEAM'], 'key': 'UIF'},
                    'project': {'id': project}, 'state': {'name': 'Ready'}}}
        _, _, _, repository, repo_id = self.scope[selected]
        def api(endpoint, *args, timeout):
            self.assertEqual(args, ('-X', 'GET'))
            self.assertEqual(timeout, 4)
            if endpoint == 'user':
                return {'login': 'maldous', 'private': 'NOT OUTPUT'}
            if endpoint == f'repos/{repository}':
                return {'full_name': repository, 'id': repo_id, 'owner': {'login':repository.split('/')[0]}, 'private':False,
                        'permissions': {'push': True}, 'delete_branch_on_merge': False,
                        'allow_merge_commit': True, 'description': 'NOT OUTPUT'}
            if endpoint == f'repos/{repository}/branches/develop':
                return {'name': 'develop', 'protected': selected == 'cq', 'commit': {'sha': HEAD}}
            if endpoint == f'repos/{repository}/rules/branches/develop':
                return [{'type':'required_status_checks','parameters':{
                    'strict_required_status_checks_policy': True,
                    'required_status_checks':[{'context':'Source assurance gate'},
                                              {'context':'NOT OUTPUT'}]}}] if selected == 'cq' else []
            raise AssertionError(f'unexpected endpoint: {endpoint}')
        return Mock(side_effect=linear), Mock(side_effect=api)

    def test_exact_scope_for_each_project_no_effect_clients(self):
        for selected in self.scope:
            with self.subTest(selected=selected):
                linear, api = self.clients(selected)
                result = self.verify(selected, linear_reader=linear, github_reader=api)
                self.assertEqual(result['repository'], self.scope[selected][3])
                self.assertEqual(result['linear_project'], self.scope[selected][2])
                self.assertEqual(result['head'], HEAD)
                self.assertTrue(result['readback_only'])
                self.assertFalse(result['registration_verified'])
                self.assertTrue(result['github_push_advertised'])
                self.assertEqual(result['branch_protected'], selected == 'cq')
                self.assertEqual(api.call_count, 4)
                self.assertEqual(linear.call_count, 2)
                self.assertNotIn('NOT OUTPUT', json.dumps(result))
                if selected == 'cq':
                    self.assertEqual(result['required_known_checks'], ['Source assurance gate'])
                    self.assertEqual(result['other_required_check_count'], 1)

    def test_unknown_scope_never_reads(self):
        reader = Mock(side_effect=AssertionError('unexpected call'))
        for selector in ('../../other', 'maldous/uif', 'ANQR', '--auto', 'cq?anything=1'):
            with self.assertRaisesRegex(SystemExit, 'unsupported verification project'):
                self.verify(selector, linear_reader=reader, github_reader=reader)
        reader.assert_not_called()

    def test_wrong_project_or_viewer_refused_before_github(self):
        linear, api = self.clients('anqr')
        baseline = linear.side_effect(self.module['_SCOPE_QUERY'], _timeout=4, id=self.scope['anqr'][1])
        other = linear.side_effect(self.module['_SCOPE_QUERY'], _timeout=4, id=self.scope['anqr'][1])
        other['issue']['project']['id'] = self.scope['cloud'][2]
        linear.side_effect = (baseline, other)
        with self.assertRaisesRegex(SystemExit, '^scoped metadata verification failed$'):
            self.verify('anqr', linear_reader=linear, github_reader=api)
        api.assert_not_called()
        other['issue']['project']['id'] = self.scope['anqr'][2]
        other['viewer']['id'] = '00000000-0000-0000-0000-000000000999'
        linear.side_effect = (baseline, other)
        with self.assertRaisesRegex(SystemExit, '^scoped metadata verification failed$'):
            self.verify('anqr', linear_reader=linear, github_reader=api)
        api.assert_not_called()

    def test_wrong_repository_and_provider_errors_emit_no_secret(self):
        linear, api = self.clients('anqr')
        api.side_effect = [{'login':'maldous'}, {'full_name':'other/repo','id':1,'private':'SECRET'}]
        with self.assertRaisesRegex(SystemExit, '^scoped metadata verification failed$'):
            self.verify('anqr', linear_reader=linear, github_reader=api)
        linear.side_effect = OSError('SECRET')
        with self.assertRaisesRegex(SystemExit, '^scoped metadata verification failed$'):
            self.verify('anqr', linear_reader=linear, github_reader=api)

    def test_public_original_disposable_stage(self):
        self._public_original_disposable_stage("anqr")

    def test_cix_public_original_disposable_stage(self):
        self._public_original_disposable_stage("cix-public")

    def test_next_public_stages(self):
        for k in ("anqr-1586","anqr-1527","cloud-source"):
            with self.subTest(k=k): self._public_original_disposable_stage(k)

    def _public_original_disposable_stage(self,selected):
        key, uid, project, repository, _ = self.scope[selected]
        verify = self.module["verify_public_stage"]
        with tempfile.TemporaryDirectory() as temp:
            svc = Path(temp) / "service"
            state = svc / "state"
            registry = state / "repository-routes"
            registry.mkdir(parents=True, mode=0o700)
            route_key="anqr-next" if selected.startswith("anqr-") else "cloud" if selected=="cloud-source" else selected
            route_root = svc / "home/.local/share/uif/local-inference/project-routes" / route_key
            stage = route_root / "outgoing.git"
            stage.mkdir(parents=True, mode=0o700)
            work = Path(temp) / "work"
            def git(*args):
                return subprocess.check_output(("git", "-c", "user.name=Test", "-c",
                    "user.email=test@example.invalid", *args), stderr=subprocess.DEVNULL).decode().strip()
            git("init", "--bare", str(stage))
            git("init", "-b", "develop", str(work))
            path = sorted(self.module["_PUBLIC_SOURCE_PATHS"][selected])[0]
            (work / path).parent.mkdir(parents=True)
            (work / path).write_text("prior\n")
            git("-C", str(work), "add", ".")
            git("-C", str(work), "commit", "-m", "base")
            base = git("-C", str(work), "rev-parse", "HEAD")
            branch = "feature/" + key.lower() + "-test"
            git("-C", str(work), "switch", "-c", branch)
            (work / path).write_text("candidate\n")
            git("-C", str(work), "commit", "-am", "candidate")
            head = git("-C", str(work), "rev-parse", "HEAD")
            tree = git("-C", str(work), "rev-parse", "HEAD^{tree}")
            git("-C", str(work), "push", str(stage), branch)
            item = dict(ID=uid, Identifier=key, TeamID=self.module["_SCOPE_TEAM"], TeamKey="UIF",
                        ProjectID=project, RouteIdentityKnown=True)
            original = dict(issue_id=uid, identifier=key, branch_name=branch,
                            route=dict(key=route_key, team_id=item["TeamID"], project_id=project,
                                       clone_url="https://github.com/" + repository + ".git",
                                       base_branch="develop", root=str(route_root/"workspaces"),
                                       staging_url=str(stage), issue_ids=[uid]))
            if selected=="cix-public":
                original["route"]["reviewer_profile"]="cix-reviewer"
            digest = hashlib.sha256(b"synthetic handoff").hexdigest()
            intent = dict(issue_id=uid, identifier=key, route_key=route_key, repository=original["route"]["clone_url"],
                          stage=str(stage), branch=branch, run_id="run-abc", head=head, base=base,
                          tree=tree, handoff_sha256=digest)
            run = dict(Identifier=key, runID="run-abc", Status="succeeded", Kind="", branchName=branch,
                       repositoryRoute=original, publicationPending=intent)
            def write(name, binding):
                f = registry/name
                f.write_text(json.dumps(binding))
                f.chmod(0o600)
            uid_hash = hashlib.sha256(uid.encode()).hexdigest()
            write("route-"+uid_hash+".json", original)
            write("stage-"+uid_hash+".json", intent)
            write("handoff-"+hashlib.sha256((uid+"\0run-abc").encode()).hexdigest()+".json",
                  dict(issue_id=uid, run_id="run-abc", sha256=digest,
                       contents=base64.b64encode(b"synthetic handoff").decode()))
            # Only the installed signer fingerprint is substituted: Git,
            # private originals, branch, tree and handoff readback are real.
            sha = hashlib.sha256
            def signer_aware(data=b""):
                if data == b"Test <test@example.invalid>\nTest <test@example.invalid>\n":
                    return Mock(hexdigest=lambda: "f39dd8b3caa9c2f42b717d046c323e37ca928a78c1cd1ec5282272fb030924a9")
                return sha(data)
            with patch.dict(verify.__globals__, svc=svc, state=state), patch.object(hashlib, "sha256", signer_aware):
                self.assertEqual(verify(selected,item,run)["paths"], [path])
                # Real transition cache omitted the UUID but retained ANQR's
                # exact slug. The original private receipt still binds UUID.
                exact_slug=self.module["_CACHED_PUBLIC_PROJECT_SLUGS"][selected]
                selector=lambda item: self.module["public_selector"](item)==selected
                cached=dict(item,ProjectID="",ProjectSlug=exact_slug)
                self.assertEqual(verify(selected,cached,run)["paths"],[path])
                self.assertTrue(selector(cached))
                for changed in (dict(cached,ProjectID="wrong"),dict(cached,ProjectSlug="wrong")):
                    self.assertFalse(selector(changed))
                    with self.assertRaisesRegex(SystemExit,"pilot identity"):
                        verify(selected,changed,run)
                with self.assertRaisesRegex(SystemExit, "pilot identity"):
                    verify(selected, dict(item, ProjectID="wrong"), run)
                with patch.dict(self.module["_PUBLIC_SOURCE_PATHS"], {selected:frozenset(("wrong",))}):
                    with self.assertRaisesRegex(SystemExit, "file scope"):
                        verify(selected,item,run)
                if selected=="cix-public":
                    original["route"]["reviewer_profile"]="wrong"
                    write("route-"+uid_hash+".json",original)
                    with self.assertRaisesRegex(SystemExit,"route mismatch"):
                        verify(selected,item,run)
                    original["route"]["reviewer_profile"]="cix-reviewer"
                    write("route-"+uid_hash+".json",original)
                original["route"]["clone_url"] = "https://github.com/cix-project/cix-operations.git"
                write("route-"+uid_hash+".json",original)
                with self.assertRaisesRegex(SystemExit, "route mismatch"):
                    verify(selected,item,run)

    def test_cli_does_not_enroll_or_run(self):
        linear, api = self.clients('cloud')
        forbidden = Mock(side_effect=AssertionError('effect route'))
        with patch.dict(self.module['cli'].__globals__, linear=linear, pub={'api':api},
                        automatic=forbidden, recover_originals=forbidden,
                        feedback=forbidden, required_feedback=forbidden):
            with contextlib.redirect_stdout(io.StringIO()) as output:
                self.module['cli'](['--verify-scoped-project','cloud'],
                                   enroll_issue=forbidden, enroll_recovery=forbidden,
                                   reenter_reserved=forbidden)
            self.assertEqual(json.loads(output.getvalue())['project'], 'cloud')
            with self.assertRaisesRegex(SystemExit, 'unbound publisher entrypoint'):
                self.module['cli'](['--verify-scoped-project','cloud','--auto'])
        forbidden.assert_not_called()


if __name__ == '__main__':
    unittest.main()
