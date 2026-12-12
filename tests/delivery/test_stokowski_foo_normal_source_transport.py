from dataclasses import asdict
import os
import socket
from unittest import IsolatedAsyncioTestCase, TestCase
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
        witness = ReleasedPublication("UIF", repository, "3"*64, "4"*64, "a"*40)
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
            observe_release.return_value=ReleasedPublication("UIF", repository, "3"*64, "4"*64)
            with self.assertRaisesRegex(Hold,"source_release"):
                await owner(server,raw)
            refresh.assert_awaited_once_with(witness)
            observe.return_value=None
            self.assertIsNone(decode(await owner(server,
                _request(install,release,"observe",witness.operation)))["receipt"])
            refresh.assert_awaited_once_with(witness)


class SourceReleaseReadback(TestCase):
    def test_checkout_owner_reads_only_the_exact_native_release(self):
        from uif.stokowski_foo_normal_source_transport import (
            _release_request, bind_foo_native_source_release_ingress,
        )
        from unittest.mock import patch
        owner = ControlProcessIdentity(os.getpid(), "5"*32)
        observed = ReleasedPublication("UIF", "maldous/uif", "3"*64, "4"*64, "a"*40)
        proof = AsyncMock(return_value=observed)
        selected = Mock(return_value=owner)
        ingress = bind_foo_native_source_release_ingress(installation_sha256="1"*64,
            release_sha256="2"*64, observe_source_owner=selected, observe_release=proof)
        peer, prior = Mock(), Mock(return_value=False)
        with patch("uif.stokowski_foo_normal_source_transport._peer_equals") as auth:
            unrelated = {"schema":"separate-custody"}
            self.assertFalse(ingress(peer, b"other", unrelated, prior))
            auth.assert_not_called()
            raw = _release_request("1"*64,"2"*64,observed.completion_sha256)
            self.assertTrue(ingress(peer,raw,decode(raw),prior))
            auth.assert_called_once_with(peer,0,owner.pid)
            proof.assert_awaited_once_with(observed.completion_sha256)
            self.assertEqual(decode(peer.sendall.call_args.args[0])["witness"],asdict(observed))
            selected.side_effect=[owner,ControlProcessIdentity(owner.pid+1,"6"*32)]
            with self.assertRaisesRegex(Hold,"owner_changed"):
                ingress(peer,raw,decode(raw),prior)
            peer.sendall.assert_called_once()
