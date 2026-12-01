from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from uif.effect_authority import SourcePin
from uif.handoff_store import Hold
from uif.stokowski_cloudflare.ordinary_foo_native_host_binding import _source_reader


class OrdinaryFooNativeHostBindingTest(unittest.TestCase):
    def setUp(self):
        self.source = SourcePin('maldous/offmenu', 'develop', 'a' * 40, 'a' * 40, 'b' * 40)

    def _record(self, bundle, bundle_sha256):
        return {'source': asdict(self.source), 'current_develop': self.source.base,
                'bundle': str(bundle), 'bundle_sha256': bundle_sha256,
                'project_root': '/private/verified/offmenu'}

    def _observe(self, records, record):
        reader = _source_reader(records)
        with (patch('uif.stokowski_cloudflare.ordinary_foo_native_host_binding.protected_record',
                    return_value=record),
              patch('uif.stokowski_cloudflare.ordinary_foo_native_host_binding.subprocess.check_output',
                    return_value=f'{self.source.base}\trefs/heads/develop\n')):
            return reader(self.source)

    def test_accepts_legitimate_stream_verified_bundle_above_legacy_four_megabytes(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            bundle = root / 'offmenu.bundle'
            # This remains small for a unit test but proves the retired 4 MiB
            # reader cap cannot reject a valid ordinary source bundle.
            bundle.write_bytes(b'x' * (4 * 1024 * 1024 + 1))
            bundle_sha256 = sha256(bundle.read_bytes()).hexdigest()
            observed = self._observe(root, self._record(bundle, bundle_sha256))
            self.assertEqual((observed.source, observed.current_develop, observed.bundle,
                              observed.bundle_sha256),
                             (self.source, self.source.base, bundle, bundle_sha256))

    def test_refuses_bad_digest_and_preparation_limit_without_materializing_bundle(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            bundle = root / 'offmenu.bundle'
            bundle.write_bytes(b'exact')
            with self.assertRaisesRegex(Hold, 'authority_detached_bundle_digest'):
                self._observe(root, self._record(bundle, '0' * 64))
            with patch('uif.stokowski_cloudflare.native_workspace_preparation._BUNDLE_LIMIT', 4):
                with self.assertRaisesRegex(Hold, 'authority_detached_bundle_type_or_size'):
                    self._observe(root, self._record(bundle, sha256(bundle.read_bytes()).hexdigest()))
