"""Offline trusted-adapter discovery, removal and recovery contracts."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import external_free as adapters


def descriptor(identifier='unfamiliar'):
    return {'schema': 'uif-provider-adapter/1', 'id': identifier,
            'base_url': 'https://example.invalid/v1/', 'catalog_path': 'models',
            'model_prefix': 'openai/', 'zero_price_only': True}


class TrustedAdapterDiscovery(unittest.TestCase):
    def test_unambiguous_endpoint_and_distinct_capability_limits(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            directory = root / "provider-adapters"
            directory.mkdir(mode=0o700)
            path = directory / "unfamiliar.json"
            def load(raw):
                path.unlink(missing_ok=True)
                path.write_text(raw)
                path.chmod(0o400)
                return adapters.adapters(root)
            valid = dict(descriptor(), input_token_limit=8192, qualification_parallelism=2)
            self.assertEqual(load(json.dumps(valid))["unfamiliar"].input_token_limit, 8192)
            self.assertFalse(load('{"id":"unfamiliar",' + json.dumps(valid)[1:]))
            for change in (dict(base_url="https://user@example.invalid/v1/"),
                           dict(catalog_path="../models"), dict(catalog_path="//other.invalid"),
                           dict(input_token_limit=0), dict(qualification_parallelism=129)):
                self.assertFalse(load(json.dumps(valid | change)))

    def test_secure_unfamiliar_adapter_admits_only_zero_price_tool_models(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name); root.chmod(0o700)
            directory = root / 'provider-adapters'; directory.mkdir(mode=0o700)
            record = directory / 'unfamiliar.json'; record.write_text(json.dumps(descriptor())); record.chmod(0o400)
            found = adapters.adapters(root)
            self.assertEqual(set(found), {'unfamiliar'})
            with patch.object(adapters, 'adapters', return_value=found):
                accepted = adapters.catalog_routes('unfamiliar', {'data': [
                    {'id': 'vendor/model', 'active': True, 'capabilities': {'tools': True},
                     'data_used_for_training': False, 'pricing': {'input': '0', 'output': 0}, 'context_length': 42},
                    {'id': 'vendor/paid', 'active': True, 'capabilities': {'tools': True},
                     'data_used_for_training': False, 'pricing': {'input': '0.01', 'output': 0}, 'context_length': 42},
                ]})
                self.assertEqual(accepted, {'external:unfamiliar/vendor/model': 42})
                self.assertEqual(adapters.identity({'api_base': 'https://example.invalid/v1',
                                                    'model': 'openai/vendor/model'}),
                                 'external:unfamiliar/vendor/model')

    def test_insecure_or_malformed_record_is_not_an_adapter(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name); root.chmod(0o700)
            directory = root / 'provider-adapters'; directory.mkdir(mode=0o700)
            record = directory / 'unfamiliar.json'; record.write_text('{}'); record.chmod(0o400)
            self.assertEqual(adapters.adapters(root), {})
            record.chmod(0o600); record.write_text(json.dumps(descriptor()))
            self.assertEqual(adapters.adapters(root), {})

    def test_hot_loss_removes_only_lost_adapter_and_restoration_requires_requalification(self):
        first = adapters.Adapter('one', 'https://one.invalid/v1/', 'models', 'openai/')
        second = adapters.Adapter('two', 'https://two.invalid/v1/', 'models', 'openai/')
        current = {'one': first, 'two': second}
        admitted = {'external:one/a': 'one-proof', 'external:two/b': 'two-proof'}
        after_loss = adapters.retain_qualified(admitted, {'two'})
        self.assertEqual(after_loss, {'external:two/b': 'two-proof'})
        # Restoring an adapter does not revive its old admission: it must pass
        # the fresh zero-price tool qualification again.
        self.assertEqual(adapters.retain_qualified(after_loss, current), after_loss)


if __name__ == '__main__':
    unittest.main()
