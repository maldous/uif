import io
import os
from pathlib import Path
from types import SimpleNamespace
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from uif.handoff_store import Hold, wire
from uif.stokowski_cloudflare import ordinary_guarded_stock_child as child


class GuardedStockChildTest(unittest.TestCase):
    def _request(self, **changes):
        value = {'schema':'uif.ordinary-guarded-stock-turn/1', 'request_sha256':'a'*64,
                 'prompt':'review only the sealed candidate', 'model':'approved-model', 'effort':'medium',
                 'workspace':'/private/workspace', 'codex_home':'/private/attempt/codex-home',
                 'callback_path':'/private/attempt/decision.json', 'timeout_seconds':60,
                 'expected_user_id':'review-user', 'expected_plan_type':'plus'}
        return wire({**value, **changes})

    def test_accepts_only_canonical_sealed_request(self):
        request = child._request(self._request())
        self.assertEqual(request['callback_path'].name, 'decision.json')

    def test_refuses_extra_fields_or_noncanonical_json(self):
        with self.assertRaises(Hold):
            child._request(wire({'schema':'uif.ordinary-guarded-stock-turn/1'}))
        with self.assertRaises(Hold):
            child._request(b'{"schema":"uif.ordinary-guarded-stock-turn/1", "request_sha256":"a"}')

    def test_refuses_model_or_provider_reroute_before_decision(self):
        process = Mock()
        process.stdout.readline.return_value = wire({
            'method':'model/rerouted', 'params':{'threadId':'thread-1','turnId':'turn-1'}}) + b'\n'
        rpc = child._RPC(process)
        rpc.request = Mock(return_value={'turn':{'id':'turn-1'}})
        with self.assertRaisesRegex(Hold, 'reroute'):
            rpc.turn('thread-1', 'approved-model', 'review')

    def test_stream_adapter_emits_only_current_structured_decision(self):
        self._stream()

    def _stream(self, *, native=False, report_candidate='c' * 40):
        thread = '00000000-0000-4000-8000-000000000004'
        responses = [
            {'id':1, 'result':{}},
            {'id':2, 'result':{'userId':'review-user',
             'account':{'type':'chatgpt','planType':'plus'}}},
            {'id':3, 'result':{'thread':{'id':thread, 'ephemeral':True,
             'modelProvider':'openai'}, 'model':'approved-model', 'modelProvider':'openai',
             'approvalPolicy':'never', 'cwd':None, 'serviceTier':None,
             'sandbox':{'type':'readOnly','networkAccess':False}}},
            {'id':4, 'result':{'userId':'review-user',
             'account':{'type':'chatgpt','planType':'plus'}}},
            {'id':5, 'result':{'turn':{'id':'turn-1'}}},
            {'method':'turn/completed', 'params':{'threadId':thread, 'turn':{
             'id':'turn-1', 'status':'completed', 'error':None, 'itemsView':'summary',
             'items':[{'type':'agentMessage', 'text':'{"accepted":true}'}]}}},
        ]
        report = {'summary': 'Checked the sealed candidate', 'verdict': 'approve',
                  'claims': [{'claim': 'Exact change', 'evidence': 'Exact diff', 'source': 'fixture.md'}],
                  'routing': {'candidate': report_candidate}}
        if native:
            responses[-1]['params']['turn']['items'][0]['text'] = wire(report).decode()
            responses.append({'id': 6, 'result': responses[1]['result']})
        class Writer(io.BytesIO):
            closed_by_adapter = False
            def close(self): self.closed_by_adapter = True
        with tempfile.TemporaryDirectory() as root:
            root = Path(root); attempt = root / 'attempt'; home = attempt / 'codex-home'
            home.mkdir(parents=True); workspace = root / 'workspace'; workspace.mkdir()
            callback = attempt / 'decision-event.json'
            raw = self._request(workspace=str(workspace), codex_home=str(home),
                                callback_path=str(callback), schema='uif.ordinary-guarded-stock-turn/2',
                                evaluation_sha256='b' * 64)
            if native:
                binding = {'request_sha256':'d' * 64, 'candidate':'c' * 40}
                raw = wire(child.decode(raw) | {'schema':child.NATIVE_REVIEW_TURN, 'native_review':binding})
            responses[2]['result']['cwd'] = str(workspace)
            reader = io.BytesIO(b''.join(wire(row) + b'\n' for row in responses))
            writer = Writer()
            polls = []
            if native and report_candidate != 'c' * 40:
                with self.assertRaisesRegex(Hold, 'native_report'):
                    child.run_stream(reader=reader, writer=writer, raw=raw)
                self.assertFalse(callback.exists())
                return
            result = child.run_stream(reader=reader, writer=writer, raw=raw,
                                      check_live=lambda: polls.append(True) or True)
            expected = {'report':report, 'native_review':binding} if native else {'accepted':True}
            self.assertEqual(result, {'thread_id':thread, 'turn_id':'turn-1', **expected})
            self.assertTrue(writer.closed_by_adapter)
            self.assertGreater(len(polls), 1)
            self.assertEqual(child.decode(callback.read_bytes()), {
                'schema':child.NATIVE_REVIEW_EVENT if native else 'uif.ordinary-guarded-stock-decision/2',
                'request_sha256':'a'*64, 'evaluation_sha256':'b' * 64, **result})

    def test_stream_preserves_substantiated_native_report(self):
        self._stream(native=True)

    def test_stream_cannot_emit_a_report_for_another_candidate(self):
        self._stream(native=True, report_candidate='f' * 40)

    def test_refuses_free_entitlement_before_opening_stream(self):
        with self.assertRaisesRegex(Hold, 'paid_entitlement'):
            child._request(self._request(expected_plan_type='free'))

    def test_real_pipe_stalled_partial_line_hits_absolute_deadline(self):
        read_fd, write_fd = os.pipe()
        reader = os.fdopen(read_fd, 'rb', buffering=0)
        try:
            os.write(write_fd, b'{"id":1')
            rpc = child._RPC(reader, io.BytesIO(), time.monotonic() + 0.03)
            with self.assertRaisesRegex(Hold, 'deadline'):
                rpc._read()
        finally:
            reader.close()
            os.close(write_fd)

    def test_protected_callback_root_must_be_exact_root_witness(self):
        root = Path('/protected/witness')
        raw = self._request(codex_home='/role-runtime/attempts/one/codex-home',
                            callback_path=str(root / 'decision-event.json'))
        metadata = SimpleNamespace(st_mode=0o40700, st_uid=0)
        with patch.object(child.os, 'lstat', return_value=metadata):
            request = child._request(raw, callback_root=root)
        self.assertEqual(request['callback_path'], root / 'decision-event.json')
        wrong = self._request(codex_home='/protected/codex-home',
                              callback_path=str(root / 'other.json'))
        with patch.object(child.os, 'lstat', return_value=metadata):
            with self.assertRaisesRegex(Hold, 'callback_root'):
                child._request(wrong, callback_root=root)

    def test_bound_turn_requires_exact_evaluation_digest(self):
        for pin in ('', 'x' * 64):
            with self.subTest(pin=pin), self.assertRaises(Hold):
                child._request(self._request(schema='uif.ordinary-guarded-stock-turn/2',
                                            evaluation_sha256=pin))

    def test_liveness_checker_must_return_exact_true(self):
        rpc = child._RPC(io.BytesIO(), io.BytesIO(), time.monotonic() + 1,
                         check_live=lambda: 1)
        with self.assertRaisesRegex(Hold, 'live'):
            rpc._read()
