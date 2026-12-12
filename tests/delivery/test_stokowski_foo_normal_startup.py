from pathlib import Path
import unittest
from unittest.mock import Mock,patch

from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_foo_delivery_site import FooGitPublisher, FooIndependentReviewer
from uif.stokowski_foo_normal_owner_configuration import FooNormalOwnerConfiguration
from uif.stokowski_foo_normal_startup import bind_foo_normal_native_startup
from uif.handoff_store import Hold


class Startup(unittest.TestCase):
    def test_complete_startup_passes_live_deployment_and_distinct_custody_to_native(self):
        config=FooNormalOwnerConfiguration('1'*64,'2'*64,
            *(Path('/example')/x for x in ('work','heads','records','stages','leaves','publisher')),
            OwnerEndpoint(Path('/run/p.sock'),0),OwnerEndpoint(Path('/run/c.sock'),983),
            OwnerEndpoint(Path('/run/n.sock'),1000),'control.service')
        publisher=FooGitPublisher(Mock(),Mock(uid=1000,workspace_root=config.workspace_root),Mock(),Mock())
        reviewer=FooIndependentReviewer(Mock(),Mock(),Mock())
        author=Mock(return_value={'normal':'native'})
        m='uif.stokowski_foo_normal_startup.'
        args=dict(config=config,composition=Mock(),publication=Mock(),mounted_author_site=author,
            observe_author_original=Mock(),observe_delivery_candidate=Mock(),publisher=publisher,
            reviewers=(reviewer,),deployment_endpoint=OwnerEndpoint(Path('/run/d.sock'),0),
            deployment_unit='deploy.service',custody_unit='custody.service',journal_root=Path('/journal'),
            event_root=Path('/event'),evidence_root=Path('/evidence'),observe_refresh=Mock(),refresh_source=Mock(),
            select_standing_source=Mock(),can_refill=Mock(),request_refill=Mock())
        with patch(m+'bind_bounded_foo_deployment_verifier') as verifier, \
             patch(m+'bind_foo_publication_runtime',return_value=('settlement','refill',lambda x:x)) as runtime, \
             patch('uif.stokowski_cloudflare.ordinary_foo_native_site.get_inputs',
                   return_value={'normal_workspace':('shared',)}) as site:
            result=bind_foo_normal_native_startup(**args)
            self.assertIs(result.delivery_ports.publisher,publisher)
            self.assertEqual(result.delivery_ports.reviewers,(reviewer,))
            self.assertEqual(result.delivery_ports.publication_only,'settlement')
            self.assertIs(runtime.call_args.kwargs['verify_live_deployment'],verifier.return_value)
            self.assertEqual(result.native_site(assembly=Mock(),stop=Mock(),composition=args['composition'],
                                               observe_publication_completion=Mock()),{'normal':'native'})
            self.assertEqual(len(site.call_args.kwargs['custody_evidence']),2)
            author.assert_called_once()
        with self.assertRaisesRegex(Hold,'normal_native_startup'):
            bind_foo_normal_native_startup(**(args|{'reviewers':()}))
