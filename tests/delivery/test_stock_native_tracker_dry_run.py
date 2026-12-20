"""Run the retained Foo CLI against a local synthetic Linear HTTP endpoint."""
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import subprocess
import tempfile
from threading import Thread
import unittest


ROOT = Path(__file__).resolve().parents[2]
LAUNCH = Path('/opt/uif-stokowski/native-core-20261113-a1/uif249-readable-native-inputs-20261114/launch.original.py')
PYTHON = Path('/opt/offmenu-stokowski-current/venv/bin/python')


@unittest.skipUnless(LAUNCH.is_file() and PYTHON.is_file(), 'requires retained Foo launcher')
class NativeDryRunTest(unittest.TestCase):
    def test_stdin_authenticates_candidate_queries_only(self):
        seen = []
        class Tracker(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                seen.append((self.headers.get('Authorization') == 'fixture-only',
                             body['query'].strip(), body['variables']['projectSlug']))
                data = b'{"data":{"issues":{"nodes":[],"pageInfo":{"hasNextPage":false}}}}'
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *_):
                pass

        with tempfile.TemporaryDirectory() as directory, HTTPServer(('127.0.0.1', 0), Tracker) as server:
            cfg = json.loads((ROOT / 'config/stokowski-native-codex.yaml').read_text())
            for project in cfg['projects']:
                project['tracker']['endpoint'] = f'http://127.0.0.1:{server.server_port}/graphql'
            workflow = Path(directory) / 'workflow.yaml'
            workflow.write_text(json.dumps(cfg))
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                result = subprocess.run([PYTHON, '-I', '-B', LAUNCH, '--dry-run', workflow], cwd=directory,
                                        env={'PATH':'/usr/bin:/bin'}, input='fixture-only\n', text=True,
                                        capture_output=True, timeout=15, check=True)
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual(result.stdout.count('0 candidate issue(s)'), 2)
        self.assertNotIn('fixture-only', result.stdout + result.stderr)
        self.assertEqual([row[2] for row in seen], [p['tracker']['project_slug'] for p in cfg['projects']])
        for authenticated, query, _ in seen:
            self.assertTrue(authenticated)
            self.assertRegex(query, r'^query\s*[(A-Za-z_]')
            self.assertIn('issues(', query)
