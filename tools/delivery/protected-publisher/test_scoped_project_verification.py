import contextlib
import io
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent
VIEWER = '00000000-0000-0000-0000-000000000012'
HEAD = 'a' * 40


class ScopedProjectVerification(unittest.TestCase):
    def setUp(self):
        self.module = runpy.run_path(str(ROOT / 'finish-document'))
        self.scope = self.module['_SCOPED_PILOTS']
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
                return {'full_name': repository, 'id': repo_id, 'owner': {'login':'maldous'},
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
                self.assertEqual(linear.call_count, 1 if selected == 'uif' else 2)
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
        baseline = linear.side_effect(self.module['_SCOPE_QUERY'], _timeout=4, id=self.scope['uif'][1])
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
