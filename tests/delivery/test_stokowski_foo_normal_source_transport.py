from dataclasses import asdict
import os
import socket
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock

from uif.effect_authority import SourcePin
from uif.handoff_store import Hold, decode
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_normal_source_transport import _request, bind_foo_normal_source_owner
from uif.stokowski_foo_refill import RefillSourceReceipt, ReleasedPublication


class SourceOwnerTransport(IsolatedAsyncioTestCase):
    async def test_real_unix_peer_and_exact_release_only(self):
        repository = "maldous/uif"
        install, release = "1"*64, "2"*64
        witness = ReleasedPublication("UIF", repository, "3"*64, "4"*64)
        receipt = RefillSourceReceipt(witness.operation,
              SourcePin(repository, "develop", "a"*40, "a"*40, "b"*40), witness.release_sha256)
        identity = ControlProcessIdentity(os.getpid(),"5"*32)
        observe_native = Mock(return_value=identity)
        observe_release = AsyncMock(return_value=witness)
        refresh, observe = AsyncMock(), AsyncMock(return_value=receipt)
        owner = bind_foo_normal_source_owner(installation_sha256=install,
            release_sha256=release,repository=repository,native_uid=os.geteuid(),
            observe_native=observe_native,observe_release=observe_release,
            refresh_source=refresh,observe_refresh=observe)
        native, server = socket.socketpair()
        with native,server:
            raw = _request(install,release,"refresh",witness.completion_sha256)
            received = decode(await owner(server,raw))
            self.assertEqual(received["receipt"],asdict(receipt))
            refresh.assert_awaited_once_with(witness)
            observe.assert_awaited_once_with(witness.operation)
            self.assertEqual(observe_release.await_count,2)
            with self.assertRaisesRegex(Hold,"scope"):
                await owner(server,_request(install,"6"*64,"refresh",witness.completion_sha256))
            with self.assertRaisesRegex(Hold,"release"):
                await owner(server,_request(install,release,"refresh","7"*64))
            observe_native.return_value=ControlProcessIdentity(os.getpid()+1,"8"*32)
            with self.assertRaisesRegex(Hold,"transport_peer"):
                await owner(server,raw)
            refresh.assert_awaited_once_with(witness)
            observe_native.return_value=identity
            observe.return_value=None
            self.assertIsNone(decode(await owner(server,
                _request(install,release,"observe",witness.operation)))["receipt"])
            refresh.assert_awaited_once_with(witness)
