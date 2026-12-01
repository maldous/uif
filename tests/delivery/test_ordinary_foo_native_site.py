from pathlib import Path
import unittest
from unittest.mock import Mock

from uif.stokowski_cloudflare import ordinary_foo_native_site as site
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint


class FooNativeSiteTest(unittest.TestCase):
    def test_build_installs_live_broker_and_returns_fixed_role_inputs(self):
        material = site.FooNativeMaterial(
            release_binding_sha256='1' * 64, installation_sha256='2' * 64,
            native_uid=1000, control_uid=983, projects=('UIF',),
            workspace_roots={'UIF': Path('/work/uif')}, journal_root=Path('/journal'),
            control_workspace_endpoint=OwnerEndpoint(Path('/run/control-workspace.sock'), 983))
        sources = site.FooNativeSources(Mock(), Mock(), Mock())
        broker = Mock(observe_native_scope=Mock(), observe_authority_issue=Mock(),
                      observe_source=Mock())
        composition = Mock()
        composition.install_ordinary_native_broker.return_value = broker
        result = site.build_native_inputs(material=material, sources=sources,
                                          composition=composition)
        self.assertEqual(set(result), {'evidence', 'journal_root', 'workspace_roots', 'projects',
                                       'evidence_ingress'})
        composition.install_ordinary_native_broker.assert_called_once()
        self.assertEqual(result['projects'], ('UIF',))
        self.assertTrue(callable(result['evidence_ingress']))
