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

    def test_checkout_packet_cannot_export_without_the_exact_release_and_enrolled_process(self):
        from hashlib import sha256
        from unittest.mock import patch
        from uif.stokowski_foo_checkout_export import FooCheckoutExport
        from uif.stokowski_foo_normal_source_transport import (
            _EXPORT_SCHEMA, _release_request, bind_foo_native_source_release_ingress,
        )
        owner = ControlProcessIdentity(os.getpid(), "5"*32)
        witness = ReleasedPublication("UIF", "maldous/uif", "3"*64, "4"*64, "a"*40)
        source = SourcePin(witness.repository, "develop", "b"*40, "b"*40, "c"*40)
        bundle = b"fixture pack\x00\n"
        proof = AsyncMock(return_value=witness)
        checkout = Mock(return_value=FooCheckoutExport(source, bundle, sha256(bundle).hexdigest()))
        ingress = bind_foo_native_source_release_ingress(installation_sha256="1"*64,
            release_sha256="2"*64, observe_source_owner=lambda: owner,
            observe_release=proof, export_checkout=checkout)
        peer, prior = Mock(), Mock()
        raw = _release_request("1"*64, "2"*64, witness.completion_sha256, schema=_EXPORT_SCHEMA)
        with patch("uif.stokowski_foo_normal_source_transport._peer_equals") as auth:
            self.assertTrue(ingress(peer, raw, decode(raw), prior))
            auth.assert_called_once_with(peer, 0, owner.pid)
            checkout.assert_called_once_with(witness)
            header, payload = peer.sendall.call_args.args[0].split(b"\n", 1)
            self.assertEqual(payload, bundle)
            self.assertEqual(decode(header)["source"], asdict(source))
            proof.side_effect = [witness, None]
            with self.assertRaisesRegex(Hold, "checkout_changed"):
                ingress(peer, raw, decode(raw), prior)
            peer.sendall.assert_called_once()


class SourceCheckoutReader(IsolatedAsyncioTestCase):
    async def test_socket_roundtrip_binds_the_wire_to_the_exact_witness(self):
        from hashlib import sha256
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from threading import Thread
        from unittest.mock import patch
        from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint, _read_deadline
        from uif.stokowski_foo_checkout_export import FooCheckoutExport
        from uif.stokowski_foo_normal_source_transport import (
            bind_foo_native_source_release_ingress, bind_foo_source_checkout_reader,
        )
        native_uid = os.geteuid()
        witness = ReleasedPublication("UIF", "maldous/uif", "3"*64, "4"*64, "a"*40)
        bundle = b"test payload\n\x00"
        source = SourcePin(witness.repository, "develop", "b"*40, "b"*40, "c"*40)
        export = FooCheckoutExport(source, bundle, sha256(bundle).hexdigest())
        process = ControlProcessIdentity(os.getpid(), "5"*32)
        with TemporaryDirectory() as directory, socket.socket(socket.AF_UNIX) as listener:
            path = Path(directory) / "native.sock"
            listener.bind(str(path))
            listener.listen()
            ingress = bind_foo_native_source_release_ingress(installation_sha256="1"*64,
                release_sha256="2"*64, observe_source_owner=lambda: process,
                observe_release=AsyncMock(return_value=witness), export_checkout=lambda _: export)

            def server():
                for _ in range(2):
                    peer, _ = listener.accept()
                    with peer:
                        raw = _read_deadline(peer, 2)
                        ingress(peer, raw, decode(raw), Mock())

            def peer_identity(_peer, uid, pid):
                # Both test peers are in this process. Check the requested
                # role/PID separately from the real AF_UNIX framing.
                self.assertIn(uid, (0, native_uid))
                self.assertEqual(pid, process.pid)

            reader = bind_foo_source_checkout_reader(endpoint=OwnerEndpoint(path, native_uid),
                installation_sha256="1"*64, release_sha256="2"*64,
                observe_native=lambda: process, timeout=2)
            with patch("uif.stokowski_foo_normal_source_transport._peer_equals", side_effect=peer_identity), \
                 patch("uif.stokowski_foo_normal_source_transport.os.geteuid", return_value=0):
                worker = Thread(target=server, daemon=True)
                worker.start()
                self.assertEqual(await reader(witness), export)
                from dataclasses import replace
                with self.assertRaisesRegex(Hold, "checkout_reply"):
                    await reader(replace(witness, verified_merge="d"*40))
                worker.join(2)
                self.assertFalse(worker.is_alive())
