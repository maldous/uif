"""The installed inventory is visible without becoming dispatch evidence."""
from dataclasses import replace
from datetime import datetime, timezone
from hashlib import sha256
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from uif import provider_candidates as candidates
from uif.codex_metadata_bridge import CodexMetadataBinding
from uif.provider_discovery import Adapter, MetadataAdapter, NormalProviderDiscovery
from uif.provider_pool import PoolRequest, ProviderRoute
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare.launcher import no_route_provider_discovery
from uif.stokowski_cloudflare.native_composition import NativeComposition


class ProviderCandidateTests(unittest.IsolatedAsyncioTestCase):
    async def test_join_registered_refresh_waits_for_one_existing_reader(self):
        entered, release = asyncio.Event(), asyncio.Event()
        calls = 0

        async def read():
            nonlocal calls
            calls += 1
            entered.set()
            await release.wait()
            return {"qualified_models": 1}

        diagnostic = MetadataAdapter("joined-reader", read, lambda *_: {})
        discovery = NormalProviderDiscovery((), clock=lambda: 1, interval=10, timeout=2,
                                            diagnostics=(diagnostic,))

        async def start():
            await entered.wait()
            joined = asyncio.create_task(discovery.join_registered_refresh("joined-reader"))
            await asyncio.sleep(0)
            self.assertFalse(joined.done())
            release.set()
            self.assertTrue(await joined)
            self.assertEqual(calls, 1)
            self.assertFalse(await discovery.join_registered_refresh("unknown-reader"))

        await discovery.run(start)

    def test_sanitized_family_counts_match_reviewed_inventory_without_credential_references(self):
        source = Path(__file__).parents[2] / candidates.INVENTORY_SOURCE
        raw = source.read_bytes()
        self.assertEqual(sha256(raw).hexdigest(), candidates.INVENTORY_SHA256)
        rows = [row for row in json.loads(raw)['resources']
                if row['type'] == 'resource' and row['path'].startswith('u/admin/offmenu_provider_')]
        counts = {}
        for row in rows:
            family = row['path'].split('offmenu_provider_',1)[1].removesuffix('_20261028').split('__',1)[0]
            counts[family] = counts.get(family,0) + 1
        self.assertEqual(dict(candidates.FAMILIES), counts)
        self.assertEqual((len(counts),sum(counts.values())),(18,21))
        self.assertEqual(sum(row['isDraft'] for row in rows),4)
        roster = no_route_provider_discovery().roster()
        serialized = json.dumps(roster)
        for forbidden in ('u/admin/', 'API_KEY', 'TOKEN', 'api_key', 'access_token'):
            self.assertNotIn(forbidden, serialized)
        rows = {row['provider']:row for row in roster['metadata_candidates']}
        for family, count in counts.items():
            self.assertEqual(rows[family]['inventory_reference_count'],count)
            self.assertEqual(rows[family]['reader_status'],'reader-unmounted')
            self.assertIsNone(rows[family]['model'])
            self.assertIsNone(rows[family]['capabilities'])
            self.assertIsNone(rows[family]['account_observation'])
            self.assertEqual(rows[family]['funding'],'unverified')
            self.assertEqual(rows[family]['inventory_resource_state'],
                             'draft' if family in ('codebuff','ollama') else 'deployed')

    def test_exact_glm_has_documented_capabilities_without_capacity_or_entitlement(self):
        row = next(row for row in no_route_provider_discovery().roster()['metadata_candidates']
                   if row['provider'] == 'cloudflare')
        self.assertEqual(row['model'], '@cf/zai-org/glm-4.7-flash')
        self.assertEqual(row['capabilities'], ('reasoning','function-calling'))
        self.assertEqual(row['metadata_state'],'unavailable')
        self.assertEqual(row['reader_status'],'reader-unmounted')
        self.assertEqual(row['dispatch_hold'],'sender-quota-and-entitlement-unverified')
        self.assertNotIn('headroom',row)

    def test_routed_and_idle_share_inventory_preserving_real_codex_binding(self):
        port = Mock()
        remote = SimpleNamespace(routes={}, clock=lambda:datetime.now(timezone.utc))
        binding = CodexMetadataBinding(port,'fixture-account','fixture-session','codex')
        owner = NativeComposition(remote,'/unused',codex_metadata=binding)
        routed = owner._installed_provider_discovery()
        idle = no_route_provider_discovery()
        self.assertEqual(tuple(row['route_id'] for row in routed.roster()['metadata_candidates']),
                         tuple(row['route_id'] for row in idle.roster()['metadata_candidates']))
        self.assertTrue(callable(routed.diagnostics[0].read))
        self.assertIsNone(idle.diagnostics[0].read)
        self.assertIs(owner._codex_metadata,binding)
        self.assertTrue(all(row.read is None for row in routed.diagnostics[1:]))
        port.read_bound.assert_not_called()

    async def test_unmounted_inventory_does_not_poll_or_change_selection(self):
        discovery = no_route_provider_discovery()
        key = LinearKey(*(f'00000000-0000-0000-0000-00000000000{i}' for i in (1,2,3)))
        request = PoolRequest(key,'maldous/offmenu','a'*64,'b'*64,'original',
            'ordinary-software','author','new',tuple(row.route_id for row in discovery.diagnostics))
        empty = NormalProviderDiscovery((),clock=discovery.clock,interval=20,timeout=8)
        expected = empty.select(request,owner_paused=False,pending_original=False)
        self.assertIsNone(expected.route)
        async def run():
            self.assertTrue(discovery.active)
            self.assertEqual(discovery.select(request,owner_paused=False,pending_original=False),expected)
            self.assertEqual(discovery._inflight,{})
        await discovery.run(run)
        self.assertEqual(discovery._inflight,{})
        self.assertFalse(discovery.active)

    def test_join_dedupes_installed_ids_and_exact_mounted_glm_only(self):
        sentinel = MetadataAdapter('candidate-zai',None,lambda _e,**_: {'metadata_state':'unavailable'})
        route = ProviderRoute('workers-ai-offmenu','cloudflare','workers-ai',candidates.GLM_MODEL,
            'a'*64,'b'*64,'c'*64,'d'*64,'workspace','project','repo',frozenset({'author'}))
        adapter = Adapter(route,Mock(),Mock())
        result = candidates.join_candidate_diagnostics((sentinel,), (adapter,))
        self.assertIs(result[0],sentinel)
        self.assertEqual(sum(row.route_id == sentinel.route_id for row in result),1)
        self.assertNotIn('workers-ai-glm-4-7-flash',{row.route_id for row in result})
        self.assertIs(adapter.route,route)
        other = replace(adapter,route=replace(route,model='other-model'))
        self.assertIn('workers-ai-glm-4-7-flash',
                      {row.route_id for row in candidates.join_candidate_diagnostics((),(other,))})
        adapter.read.assert_not_called()
        adapter.project.assert_not_called()

    def test_log_projection_has_only_bounded_status_and_no_observation_data(self):
        roster = no_route_provider_discovery().roster()
        status = candidates.diagnostic_status(roster)
        self.assertEqual(len(status),20)
        self.assertTrue(all(len(row) == 4 for row in status))
        self.assertIn(('candidate-zai','reader-unmounted','unavailable',
                       'sender-quota-and-entitlement-unverified'),status)
        hostile = {'metadata_candidates':({'route_id':'bad\nline', 'reader_status':'x'*193,
            'metadata_state':'unavailable','dispatch_hold':'held', 'account_observation':{'secret':'never log'}},)}
        self.assertEqual(candidates.diagnostic_status(hostile),(('unknown','unknown','unavailable','held'),))
        self.assertNotIn('secret',repr(candidates.diagnostic_status(hostile)))
