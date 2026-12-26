"""Generic trusted adapter gateway tests; all traffic is a local mock transport."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx
import external_free as ext
from quota import SharedAllowance, identity


def adapter(name='unfamiliar'):
    return ext.Adapter(name, 'https://adapter.invalid/v1/', 'models', 'openai/')


def row(name='vendor/tool-model', **changes):
    value = {'id': name, 'active': True, 'capabilities': {'tools': True},
             'data_used_for_training': False, 'pricing': {'input': 0, 'output': 0},
             'context_length': 8192}
    value.update(changes)
    return value


class GenericAdapterFixtures(unittest.IsolatedAsyncioTestCase):
    def test_owner_binding_is_explicit_and_never_auto_enrolled(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name); root.chmod(0o700)
            directory = root / 'provider-adapters'; directory.mkdir(mode=0o700)
            record = directory / 'unfamiliar.json'
            record.write_text('{"schema":"uif-provider-adapter/1","id":"unfamiliar","base_url":"https://adapter.invalid/v1/","catalog_path":"models","model_prefix":"openai/","zero_price_only":true}')
            record.chmod(0o400)
            key = root / 'unfamiliar-delivery'; key.write_text('synthetic-not-a-secret\n'); key.chmod(0o400)
            with patch.dict(os.environ, {}, clear=True):
                self.assertEqual(ext.load_key('unfamiliar', root), '')
                os.environ['UIF_UNFAMILIAR_KEY_FILE'] = str(key)
                self.assertEqual(ext.load_key('unfamiliar', root), 'synthetic-not-a-secret')

    def test_paid_training_missing_tool_or_bad_origin_never_becomes_a_route(self):
        current = {'unfamiliar': adapter()}
        with patch.object(ext, 'adapters', return_value=current):
            accepted = ext.catalog_routes('unfamiliar', {'data': [row(), row('paid', pricing={'input': 1, 'output': 0}),
                row('training', data_used_for_training=True), row('no-tools', capabilities={}), row('no-window', context_length=0)]})
            self.assertEqual(accepted, {'external:unfamiliar/vendor/tool-model': 8192})
            params = {'api_base': 'https://adapter.invalid/v1/', 'model': 'openai/vendor/tool-model'}
            self.assertEqual(identity(params), 'external:unfamiliar/vendor/tool-model')
            self.assertNotEqual(identity({**params, 'api_base': 'https://adapter.invalid.evil/v1/'}),
                                'external:unfamiliar/vendor/tool-model')

    async def test_adapter_disappearance_or_base_change_invalidates_only_that_qualification(self):
        current = {'one': ext.Adapter('one', 'https://one.invalid/v1/', 'models', 'openai/'),
                   'two': ext.Adapter('two', 'https://two.invalid/v1/', 'models', 'openai/')}
        allowance = SharedAllowance()
        with patch.object(ext, 'adapters', side_effect=lambda root=ext.ROOT: dict(current)), \
             patch.object(ext, 'load_key', side_effect=lambda provider: provider + '-key' if provider in current else ''):
            allowance.refresh_external_keys()
            allowance.external_qualified = {'external:one/model': allowance.external_key_id('one-key'),
                                            'external:two/model': allowance.external_key_id('two-key')}
            # Same credential on a new endpoint must receive fresh proof.
            current['one'] = ext.Adapter('one', 'https://replacement.invalid/v1/', 'models', 'openai/')
            allowance.refresh_external_keys()
            self.assertFalse(allowance.external_binding_ready('external:one/model'))
            self.assertTrue(allowance.external_binding_ready('external:two/model'))
            allowance.external_qualified['external:one/model'] = allowance.external_key_id('one-key')
            current.pop('one')
            allowance.refresh_external_keys()
            self.assertFalse(allowance.external_binding_ready('external:one/model'))
            self.assertTrue(allowance.external_binding_ready('external:two/model'))
            current['one'] = ext.Adapter('one', 'https://replacement.invalid/v1/', 'models', 'openai/')
            allowance.refresh_external_keys()
            self.assertFalse(allowance.external_binding_ready('external:one/model'))

    async def test_mock_catalog_is_zero_spend_and_no_route_is_registered_until_qualification(self):
        current = {'unfamiliar': adapter()}
        allowance = SharedAllowance(); allowance.external_keys = {'unfamiliar': 'synthetic-key'}
        def transport(request):
            self.assertEqual(str(request.url), 'https://adapter.invalid/v1/models')
            return httpx.Response(200, json={'data': [row()]})
        original = httpx.AsyncClient
        with patch.object(ext, 'adapters', return_value=current), \
             patch('quota.httpx.AsyncClient', side_effect=lambda **kw: original(transport=httpx.MockTransport(transport), **kw)):
            routes = await allowance.external_eligible('unfamiliar')
        self.assertEqual(routes, {'external:unfamiliar/vendor/tool-model': 8192})
        self.assertFalse(allowance.external_binding_ready('external:unfamiliar/vendor/tool-model'))
