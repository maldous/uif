"""Generic adapter availability controls; no real endpoints or credentials."""
import asyncio
import os
import unittest
from unittest.mock import AsyncMock, patch
import external_free as ext
import quota


def adapter(name):
    return ext.Adapter(name, f'https://{name}.invalid/v1/', 'models', 'openai/')


class DynamicAvailability(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.enterContext(patch.object(quota, 'workers_held', return_value=False))
        self.pool = quota.SharedAllowance()
        self.pool.discover = AsyncMock()
        self.pool.ready_routes = lambda **_: {('openrouter/independent:free', 'stock')}

    async def test_missing_adapter_does_not_hide_stock_route(self):
        os.environ['OPENROUTER_API_KEY'] = 'fixture'
        self.pool.current = AsyncMock(return_value={('openrouter/independent:free', 'stock')})
        with patch.object(ext, 'adapters', return_value={}), patch.object(ext, 'load_key', return_value=''):
            self.assertEqual(await self.pool.availability(), {('openrouter/independent:free', 'stock')})

    async def test_loss_prunes_only_lost_route_and_restoration_needs_new_qualification(self):
        current = {'alpha': adapter('alpha'), 'beta': adapter('beta')}
        with patch.object(ext, 'adapters', side_effect=lambda root=ext.ROOT: dict(current)), \
             patch.object(ext, 'load_key', side_effect=lambda name: name + '-key' if name in current else ''):
            self.pool.refresh_external_keys()
            self.pool.external_qualified = {'external:alpha/model': self.pool.external_key_id('alpha-key'),
                                            'external:beta/model': self.pool.external_key_id('beta-key')}
            current.pop('alpha'); self.pool.refresh_external_keys()
            self.assertFalse(self.pool.external_binding_ready('external:alpha/model'))
            self.assertTrue(self.pool.external_binding_ready('external:beta/model'))
            current['alpha'] = adapter('alpha'); self.pool.refresh_external_keys()
            self.assertFalse(self.pool.external_binding_ready('external:alpha/model'))

    async def test_late_probe_for_removed_binding_cannot_publish_route(self):
        current = {'alpha': adapter('alpha')}
        gate = asyncio.Event()
        async def probe(provider, key):
            await gate.wait()
            return {'external:alpha/model': 8}
        with patch.object(ext, 'adapters', side_effect=lambda root=ext.ROOT: dict(current)), \
             patch.object(ext, 'load_key', side_effect=lambda name: name + '-key' if name in current else ''):
            self.pool.external_eligible = probe
            task = asyncio.create_task(self.pool.external_current('alpha', 'alpha-key'))
            await asyncio.sleep(0)
            current.clear(); self.pool.refresh_external_keys(); gate.set()
            await task
            self.assertFalse(self.pool.external_binding_ready('external:alpha/model'))

    async def test_unknown_external_identifier_is_closed(self):
        self.assertFalse(self.pool.external_binding_ready('external:unknown/model'))

class UniqueSelection(unittest.TestCase):
    def test_overlap_denies_catalog_and_stock_fallback(self):
        base = 'https://example.invalid/v1/'
        registry = {k: ext.Adapter(k, base, 'models', 'openai/') for k in ('first', 'next')}
        row = dict(id='new', capabilities=dict(tools=True), data_used_for_training=False,
                   pricing=dict(input=0, output=0), context_length=100)
        params = dict(model='openai/new', api_base=base)
        with patch.object(ext, 'adapters', return_value=registry) as snapshot:
            self.assertIsNone(quota.identity(params))
            snapshot.assert_called_once()
            self.assertEqual(ext.catalog_routes('first', dict(data=[row])), {})
            del registry['next']
            self.assertEqual(quota.identity(params), 'external:first/new')
            for conflict in [row, dict(row, active=False), dict(row, pricing=dict(input=1, output=0))]:
                for pair in [[row, conflict], [conflict, row]]:
                    self.assertEqual(ext.catalog_routes('first', dict(data=pair + [dict(row, id='ok')])),
                                     {'external:first/ok': 100})
