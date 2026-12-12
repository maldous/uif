import asyncio
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import Mock, patch

from uif.handoff_store import digest, Hold
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_foo_normal_owner_configuration import FooNormalOwnerConfiguration
from uif.stokowski_foo_native_source_refill import bind_foo_native_source_refill


class NativeSourceRefill(IsolatedAsyncioTestCase):
    async def test_only_registered_unpaused_native_owner_can_wake(self):
        root=Path('/selected')
        config=FooNormalOwnerConfiguration('1'*64,'2'*64,
            *(root/name for name in ('work','heads','records','stages','leaves','publisher')),
            OwnerEndpoint(root/'publisher.sock',0),OwnerEndpoint(root/'control.sock',983),
            OwnerEndpoint(root/'native.sock',1000),'control.service')
        profile=dict(schema='uif.foo-normal-source-owner-profile/1',
            installation_sha256=config.installation_sha256,release_sha256=config.release_sha256,
            source_unit='checkout.service',native_unit='native.service',socket='/run/refill.sock',
            native_gid=1000,source_root='/source',approval_root='/approval',
            publication_journal='/published',refresh_journal='/refresh')
        wake=Mock(return_value=True)
        owner=NS(project_name='UIF',pool=Mock(),_uif_request_refill=wake)
        owner.pool.is_paused.return_value=True
        broker=NS(_owner=Mock(return_value=(owner,asyncio.get_running_loop())))
        composition=NS(ordinary_native_broker=lambda:broker)
        prefix='uif.stokowski_foo_native_source_refill.'
        with (patch(prefix+'protected_record',return_value=profile),
              patch(prefix+'bind_standing_source_selector') as selector,
              patch(prefix+'bind_foo_normal_source_client',return_value=(Mock(),Mock()))):
            ports=bind_foo_native_source_refill(config=config,composition=composition,
                profile_path=root/'refill.json',profile_sha256=digest(profile),observe_source=Mock())
            broker._owner.assert_not_called()
            self.assertFalse(ports.can_refill())
            with self.assertRaises(Hold):
                ports.request_refill()
            wake.assert_not_called()
            owner.pool.is_paused.return_value=False
            self.assertTrue(ports.can_refill())
            self.assertTrue(ports.request_refill())
            wake.assert_called_once_with()
            for rejected in (False, None, 1, object()):
                wake.return_value=rejected
                self.assertFalse(ports.request_refill())
            self.assertEqual(await ports.select_standing_source('UIF'),selector.return_value.return_value)
            selector.return_value.assert_called_once_with('UIF')
