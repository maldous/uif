"""Offline compatibility checks for native Responses and its Cloudflare chat bridge."""
import unittest

from quota import SharedAllowance


class ResponsesDialectTests(unittest.IsolatedAsyncioTestCase):
    async def test_responses_without_messages_is_not_rewritten(self):
        request = {'model': 'cloudflare/@cf/openai/gpt-oss-20b', 'input': [{'role': 'user', 'content': 'fixture'}]}
        self.assertIsNone(await SharedAllowance().async_pre_call_deployment_hook(request, 'aresponses'))
        self.assertNotIn('messages', request)

    async def test_workers_chat_preserves_string_normalization(self):
        for model, provider in [('cloudflare/@cf/openai/gpt-oss-20b', None), ('@cf/openai/gpt-oss-20b', 'cloudflare')]:
            with self.subTest(model=model, provider=provider):
                request = {'model': model, 'custom_llm_provider': provider, 'messages': [
                    {'role': 'assistant', 'content': None, 'tool_calls': [{'id': 'call_fixture'}]},
                    {'role': 'tool', 'tool_call_id': 'call_fixture', 'content': 'fixture'},
                ]}
                original = request['messages'][0].copy()
                result = await SharedAllowance().async_pre_call_deployment_hook(request, 'acompletion')
                self.assertEqual(result['messages'][0]['content'], '')
                self.assertEqual(result['messages'][0]['tool_calls'], original['tool_calls'])
                self.assertEqual(result['messages'][1], request['messages'][1])
                self.assertEqual(request['messages'][0], original)

    async def test_non_workers_are_not_rewritten(self):
        for model, provider in [('openai/gpt-4o-mini', 'openai'), ('@cf/openai/gpt-oss-20b', 'openrouter')]:
            with self.subTest(model=model, provider=provider):
                request = {'model': model, 'custom_llm_provider': provider, 'messages': []}
                self.assertIsNone(await SharedAllowance().async_pre_call_deployment_hook(request, 'acompletion'))


if __name__ == '__main__':
    unittest.main()
