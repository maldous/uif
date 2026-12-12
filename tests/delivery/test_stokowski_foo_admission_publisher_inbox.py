import asyncio
from contextlib import contextmanager
import os
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import Mock, patch
from uuid import uuid4

from uif.handoff_store import Hold
from uif.effect_authority import Scope, SourcePin
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare.remote_authority import NativeAssignment
from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from uif.stokowski_cloudflare.ordinary_owner_transport import _ACK, _ADMISSION, _packet
from uif.stokowski_foo_admission_publisher_inbox import FooAdmissionPublisherInbox
from uif.stokowski_foo_normal_owner_package import FooAdmissionPublisherPorts
from uif.stokowski_writable_native_admission import WritableNativeAuthorAdmission

MODULE = "uif.stokowski_foo_admission_publisher_inbox"


class FooAdmissionPublisherInboxTest(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.root = folder / "inbox"
        self.release = "a"*64
        self.hint = OrdinaryAdmissionCandidate("UIF", str(uuid4()), "b"*64)
        self.other = OrdinaryAdmissionCandidate("UIF", str(uuid4()), "c"*64)

        def admission(hint):
            return WritableNativeAuthorAdmission("UIF", "FIX-1",
                NativeAssignment(Scope("repository", LinearKey("00000000-0000-4000-8000-000000000001", "00000000-0000-4000-8000-000000000002", hint.issue_id)),
                    SourcePin("maldous/uif", "develop", "1"*40, "1"*40, "2"*40),
                    "a"*64, hint.scope_sha256, 1, ("attempt",), expected_grant_sha256="3"*64),
                Path("/workspace/FIX-1"), (1, 2), ("fixture.md",), "f"*64)

        # Keep fixture custody under the current UID. Only the service
        # identity assertion is substituted, not the original persistence.
        self.enterContext(patch(MODULE + ".os", NS(getresuid=lambda: (0, 0, 0), listdir=os.listdir)))
        self.publish = Mock(side_effect=admission)
        self.ports = FooAdmissionPublisherPorts(self.publish, Mock(), Mock())

    def inbox(self):
        return FooAdmissionPublisherInbox(root=self.root, publisher=self.ports,
            control_uid=983, release_sha256=self.release)

    def notify(self, inbox, hint, release=None):
        one, two = socket.socketpair()
        with one, two, patch("uif.stokowski_cloudflare.ordinary_owner_transport._peer_equals") as check:
            one.sendall(_packet(_ADMISSION, release or self.release, hint))
            one.shutdown(socket.SHUT_WR)
            inbox.ingress()(two)
            check.assert_called_once_with(two, 983)
            return one.recv(8192)

    async def test_ack_retains_locator_and_restart_publishes_without_new_control_prepare(self):
        inbox = self.inbox()
        self.assertEqual(self.notify(inbox, self.hint), _ACK)
        self.assertEqual(self.notify(inbox, self.hint), _ACK)
        self.assertEqual(len(list(self.root.glob("*.request"))), 1)
        self.publish.assert_not_called()
        restored = self.inbox()
        await restored.drain()
        await restored.drain()
        self.publish.assert_called_once_with(self.hint)
        self.assertEqual(len(list(self.root.glob("*.published"))), 1)

    async def test_held_notice_does_not_block_another_and_wrong_release_is_refused(self):
        inbox = self.inbox()
        with self.assertRaises(Hold):
            self.notify(inbox, self.hint, "f"*64)
        self.assertFalse(self.root.exists())
        normal = self.publish.side_effect
        def select(hint):
            if hint == self.hint:
                raise Hold("placement not verified")
            return normal(hint)
        self.publish.side_effect = select
        self.notify(inbox, self.hint)
        self.notify(inbox, self.other)
        await inbox.drain()
        self.assertEqual(len(list(self.root.glob("*.published"))), 1)
        self.assertEqual({call.args[0] for call in self.publish.call_args_list}, {self.hint, self.other})
        self.publish.side_effect = normal
        await inbox.drain()
        self.assertEqual(len(list(self.root.glob("*.published"))), 2)

    async def test_live_notice_wakes_existing_publisher_loop(self):
        inbox = self.inbox()
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        published = asyncio.Event()
        real_publish = self.publish.side_effect
        def publish(hint):
            loop.call_soon_threadsafe(published.set)
            return real_publish(hint)
        self.publish.side_effect = publish
        task = asyncio.create_task(inbox.run(stop))
        try:
            self.assertEqual(await asyncio.to_thread(self.notify, inbox, self.hint), _ACK)
            await asyncio.wait_for(published.wait(), 1)
        finally:
            stop.set()
            await asyncio.wait_for(task, 2)
        self.publish.assert_called_once_with(self.hint)

    async def test_exclusive_retirement_holds_inbox_writes_and_retries_original(self):
        inbox = self.inbox()
        with patch(MODULE + '.shared_retirement_fence', side_effect=Hold('foo_retirement_fence_busy')):
            with self.assertRaisesRegex(Hold, 'fence_busy'):
                inbox.retain(self.hint)
        self.assertFalse(self.root.exists())
        inbox.retain(self.hint)
        seen = []

        @contextmanager
        def fence():
            seen.append(True)
            if len(seen) == 1:
                raise Hold('foo_retirement_fence_busy')
            yield

        stop = asyncio.Event()
        normal = self.publish.side_effect

        async def offline_worker(action, *args):
            return action(*args)

        def publish(hint):
            stop.set()
            return normal(hint)

        self.publish.side_effect = publish
        with (patch(MODULE + '.shared_retirement_fence', fence),
              patch(MODULE + '.asyncio.to_thread', offline_worker)):
            await asyncio.wait_for(inbox.run(stop), 3)
        self.assertEqual(len(seen), 2)
        self.assertEqual(len(list(self.root.glob('*.published'))), 1)
        self.publish.assert_called_once_with(self.hint)

    async def test_cancelled_drainer_keeps_shared_fence_through_receipt_write(self):
        inbox = self.inbox()
        inbox.retain(self.hint)
        publishing = asyncio.Event()
        release = asyncio.Event()
        held = asyncio.Event()
        normal = self.publish.side_effect

        async def offline_worker(action, *args):
            if action == inbox._publish_original:
                publishing.set()
                await release.wait()
            return action(*args)

        @contextmanager
        def fence():
            held.set()
            try:
                yield
                self.assertEqual(len(list(self.root.glob('*.published'))), 1)
            finally:
                held.clear()

        def publish(hint):
            self.assertTrue(held.is_set())
            return normal(hint)

        self.publish.side_effect = publish
        with (patch(MODULE + '.shared_retirement_fence', fence),
              patch(MODULE + '.asyncio.to_thread', offline_worker)):
            drain = asyncio.create_task(inbox.drain())
            try:
                await asyncio.wait_for(publishing.wait(), 2)
                drain.cancel()
                await asyncio.sleep(0)
                self.assertTrue(inbox._draining.locked())
            finally:
                release.set()
                with self.assertRaises(asyncio.CancelledError):
                    await drain
        self.assertFalse(held.is_set())
        self.assertEqual(inbox._pending(), ())
        self.publish.assert_called_once_with(self.hint)
