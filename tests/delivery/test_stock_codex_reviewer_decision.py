import unittest
from unittest.mock import AsyncMock

from uif.handoff_store import Hold
from uif.stokowski_cloudflare.stock_codex import _REVIEWER_DECISION_SCHEMA, _StockRPC


class StockCodexReviewerDecisionTest(unittest.IsolatedAsyncioTestCase):
    def _rpc(self, final):
        rpc = object.__new__(_StockRPC)
        rpc.early_events = []
        rpc.request = AsyncMock(return_value={'turn': {'id': 'turn-1'}})
        rpc.receive = AsyncMock(return_value={
            'method': 'turn/completed',
            'params': {'threadId': 'thread-1', 'turn': {
                'id': 'turn-1', 'status': 'completed', 'error': None,
                'itemsView': 'summary',
                'items': [{'type': 'agentMessage', 'phase': 'final_answer', 'text': final}],
            }},
        })
        return rpc

    async def test_requests_schema_and_returns_only_boolean_live_decision(self):
        rpc = self._rpc('{"accepted":true}')
        accepted, turn_id = await rpc.reviewer_decision(
            'thread-1', 'approved-model', 'review this exact run', _REVIEWER_DECISION_SCHEMA)
        self.assertTrue(accepted)
        self.assertEqual(turn_id, 'turn-1')
        request = rpc.request.call_args
        self.assertEqual(request.args[0], 'turn/start')
        self.assertEqual(request.args[1]['outputSchema'], _REVIEWER_DECISION_SCHEMA)
        self.assertNotIn('output-last-message', request.args[1])

    async def test_refuses_legacy_verdict_and_duplicate_keys_but_accepts_json_whitespace(self):
        accepted, _ = await self._rpc('{ "accepted" : true }').reviewer_decision(
            'thread-1', 'approved-model', 'review', _REVIEWER_DECISION_SCHEMA)
        self.assertTrue(accepted)
        for final in ('{"verdict":"accept"}', '{"accepted":true,"accepted":false}'):
            with self.subTest(final=final):
                with self.assertRaisesRegex(Hold, 'reviewer_decision|duplicate_json_key'):
                    await self._rpc(final).reviewer_decision(
                        'thread-1', 'approved-model', 'review', _REVIEWER_DECISION_SCHEMA)

    async def test_refuses_a_schema_not_fixed_for_reviewer_decisions(self):
        with self.assertRaisesRegex(Hold, 'reviewer_schema'):
            await self._rpc('{"accepted":true}').reviewer_decision(
                'thread-1', 'approved-model', 'review', {'type': 'object'})


if __name__ == '__main__':
    unittest.main()
