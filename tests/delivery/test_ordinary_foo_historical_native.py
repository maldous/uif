from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from uif.handoff_store import Hold
from uif.stokowski_cloudflare import ordinary_foo_historical_native as recovery
from uif.stokowski_cloudflare import ordinary_foo_native_pool as pool
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_cloudflare.ordinary_role_assembly import HISTORICAL_NATIVE_SCHEMA, EnrolledAssembly


class HistoricalNativeCarrierTest(unittest.TestCase):
    def setUp(self):
        self.peers = {'review-read': 883, 'control-read': 983, 'guard-source': 879, 'review-pool': 879}
        endpoints = tuple((name, OwnerEndpoint(
            Path('/run/uif-1353-review-recovery/native') / (name + '.sock'), 1000))
            for name in self.peers)
        self.assembly = EnrolledAssembly('native', 1000, 1000, 'a' * 64, 'b' * 64,
            endpoints, HISTORICAL_NATIVE_SCHEMA, tuple(self.peers.items()))
        self.config = {
            'schema': 'uif.ordinary-foo-historical-native/1',
            'installation_sha256': 'b' * 64,
            'release_binding_sha256': 'a' * 64,
            'review_pool': {},
            'historical_review_bootstrap': {},
            'managed_codex_stage': 'uif1313-normal-test',
            'managed_codex_owner_sha256': 'c' * 64,
        }

    def test_rejects_existing_socket_scope_or_installation_drift_before_opening_pool(self):
        wrong = replace(self.assembly, endpoints=tuple(
            (name, OwnerEndpoint(Path('/run/uif-1348-7cf1f8ae/native') / endpoint.path.name, 1000))
            for name, endpoint in self.assembly.endpoints))
        with patch.object(recovery, 'build_foo_native_pool_owner') as pool:
            with self.assertRaisesRegex(Hold, 'historical_native_binding'):
                recovery._bind_ports(wrong, self.config, object())
            with self.assertRaisesRegex(Hold, 'historical_native_binding'):
                recovery._bind_ports(self.assembly, dict(self.config, installation_sha256='d' * 64), object())
            pool.assert_not_called()

    def test_mounts_only_recovery_peers_and_fences_pool_lookup_and_settlement(self):
        owner = Mock()
        original_signal = object()
        state = {'signal': original_signal, 'read_native': Mock(), 'read_result': Mock(), 'prepare': Mock()}
        with patch.object(recovery, 'build_foo_native_pool_owner', return_value=('e' * 64, owner)), \
             patch.object(recovery, 'bind_foo_historical_review', return_value=state) as historical, \
             patch.object(recovery, 'bind_native_pool_review_ingress') as pool_ingress, \
             patch.object(recovery, 'bind_native_completion_result_ingress') as result_ingress:
            handlers, tick = recovery._bind_ports(self.assembly, self.config, object())
        self.assertEqual(set(handlers), set(self.peers))
        self.assertIsNone(tick)
        self.assertEqual(historical.call_args.kwargs['pool_prepare'], owner.prepare)
        self.assertEqual([call.kwargs['owner_uid'] for call in result_ingress.call_args_list], [983, 879])
        ports = pool_ingress.call_args.kwargs
        self.assertIs(ports['prepare'], state['prepare'])
        foreign = SimpleNamespace(signal=object())
        with self.assertRaisesRegex(Hold, 'historical_native_original'):
            ports['lookup'](foreign)
        with self.assertRaisesRegex(Hold, 'historical_native_original'):
            ports['settle'](foreign, object())
        owner.lookup.assert_not_called()
        owner.settle.assert_not_called()
        exact = SimpleNamespace(signal=original_signal)
        ports['lookup'](exact)
        terminal = object()
        ports['settle'](exact, terminal)
        owner.lookup.assert_called_once_with(exact)
        owner.settle.assert_called_once_with(exact, terminal)

    def test_capacity_component_uses_selected_path_and_existing_protected_pin(self):
        selected = Path('/opt/uif-stokowski/fixture-release/capacity/symphony_capacity.py')
        policy = b'{"symphony":{"pool_path":"/var/lib/uif-stokowski/runtime/pool","default_resources":{}}}'
        module = b'class AdmissionError(Exception): pass\nclass Pool: pass\n'
        config = {'schema': 'uif.ordinary-foo-native-pool/1', 'profile': {}, 'profile_sha256': 'a' * 64,
                  'reviewer': {'authority_id': 'authority', 'deployment_sha256': 'b' * 64,
                               'policy_sha256': 'c' * 64, 'session_id': 'reviewer'},
                  'review_custody': '/private/reviewer', 'capacity_module_sha256': 'd' * 64,
                  'capacity_policy_sha256': 'e' * 64, 'quota_limit_id': 'limit',
                  'quota_account_sha256': 'f' * 64, 'timeout_seconds': 25}
        stock = pool.StockCodexBinding.__new__(pool.StockCodexBinding)
        profile = Mock(reviewer_uid=883, role_policy_sha256='9' * 64)
        profile.fingerprint.return_value = config['profile_sha256']
        with patch.object(pool.os, 'getresuid', return_value=(1000,) * 3), \
             patch.object(pool.os, 'getresgid', return_value=(1000,) * 3), \
             patch.object(pool, 'GuardedEvaluatorProfile', return_value=profile), \
             patch.object(pool, '_protected_bytes', side_effect=[policy, module, policy]) as read, \
             patch.object(pool, '_private_directory'), patch.object(pool, 'bind_pool_review_launch'):
            pool.build_foo_native_pool_owner(config=dict(config, capacity_module_path=str(selected)),
                                             stock=stock, projects=('UIF', 'OffMenu'))
            self.assertEqual(read.call_args_list[1].args, (selected, config['capacity_module_sha256']))
            with self.assertRaisesRegex(Hold, 'native_pool_module_path'):
                pool.build_foo_native_pool_owner(config=dict(config, capacity_module_path='/tmp/capacity/symphony_capacity.py'),
                                                 stock=stock, projects=('UIF', 'OffMenu'))
            self.assertEqual(read.call_count, 3)
