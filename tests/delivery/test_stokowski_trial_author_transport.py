import asyncio
from dataclasses import replace
import os
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
import threading
import unittest

from uif.native_model_adapter import OpenCodeProcess, Unavailable, UnconfirmedTurn
from uif.stokowski_trial_author_owner import (
    TrialAuthorExit, TrialAuthorOwner, TrialAuthorPostimage, TrialAuthorSource, bind_trial_author_owner,
)
from uif.stokowski_trial_author_transport import (
    TrialAuthorEndpoint, TrialAuthorOriginal, bind_trial_author_client, serve_trial_author,
)


class TrialAuthorTransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_same_original_readback_and_wrong_peer_refusal(self):
        uid = os.getuid()
        with TemporaryDirectory() as directory:
            path = Path(directory) / "owner.sock"
            # The test process can run unprivileged. Actual peer credentials
            # still come from the kernel; only this fixture permits equal UIDs.
            endpoint = TrialAuthorEndpoint(path, uid, uid + 1, "fixture", "a" * 64)
            object.__setattr__(endpoint, "client_uid", uid)
            original = TrialAuthorOriginal("fixture", "a" * 64, 1, 0, "b" * 32)
            result = OpenCodeProcess(True, 0, "synthetic checked candidate", "")
            durable = {}
            launches = []
            failures = []

            source = TrialAuthorSource("d" * 40, (("fixture.md", None),))
            reserved = set()

            def reserve(key):
                if key in reserved:
                    return None
                reserved.add(key)
                return source

            def launch(key, approved, prompt):
                self.assertEqual(key, original)
                self.assertEqual(approved, source)
                launches.append(prompt)
                return TrialAuthorExit(
                    result, "e" * 32, uid + 2, True, source.commit,
                    (TrialAuthorPostimage("fixture.md", None, b"checked"),),
                )

            def adopt(key, approved, invocation, postimages, process):
                self.assertEqual(invocation, "e" * 32)
                self.assertEqual(postimages[0].content, b"checked")
                durable[key] = process

            def build_owner():
                return bind_trial_author_owner(TrialAuthorOwner(
                    uid or 1000, reserve, launch, adopt, durable.get, durable.__setitem__,
                ))

            def server(listener, binding):
                try:
                    with listener.accept()[0] as connection:
                        serve_trial_author(connection, binding, build_owner())
                except Exception as exc:
                    failures.append(exc)

            async def exchange(action, binding=endpoint, client_endpoint=endpoint):
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
                    listener.bind(str(path))
                    listener.listen(1)
                    worker = threading.Thread(target=server, args=(listener, binding))
                    worker.start()
                    try:
                        return await bind_trial_author_client(client_endpoint, timeout=3)(original, action)
                    finally:
                        await asyncio.to_thread(worker.join, 4)
                        self.assertFalse(worker.is_alive())
                        path.unlink()

            self.assertEqual(await exchange("bounded report prompt"), result)
            self.assertEqual(await exchange("bounded report prompt"), result)
            self.assertEqual(await exchange(None), result)
            self.assertEqual(launches, ["bounded report prompt"])
            self.assertEqual(failures, [])
            with self.assertRaises(UnconfirmedTurn):
                await exchange("rejected", binding=replace(endpoint, client_uid=uid + 1))
            with self.assertRaises(Unavailable):
                await exchange(None, client_endpoint=replace(endpoint, owner_uid=uid + 1))
            self.assertEqual(launches, ["bounded report prompt"])

    def test_account_readback_authenticates_peer_without_reserving_an_original(self):
        from unittest.mock import Mock

        uid = os.getuid()
        endpoint = TrialAuthorEndpoint(Path("/unused"), uid + 1, uid, "fixture", "a" * 64)
        resolve = Mock()
        read_account = Mock(return_value={"same_key": True})
        peer, server = socket.socketpair()
        with peer, server:
            peer.sendall(b'{"action":"account-readback"}')
            peer.shutdown(socket.SHUT_WR)
            serve_trial_author(server, endpoint, resolve, read_account=read_account,
                               current_owner_pid=os.getpid)
            self.assertEqual(peer.recv(4096), b'{"account":{"same_key":true}}')
        read_account.assert_called_once_with()
        resolve.assert_not_called()

    def test_owner_never_adopts_escaped_or_unsettled_candidate(self):
        from unittest.mock import Mock

        original = TrialAuthorOriginal("fixture", "a" * 64, 1, 0, "b" * 32)
        source = TrialAuthorSource("c" * 40, (("docs/approved.md", None),))
        exited = TrialAuthorExit(
            OpenCodeProcess(True, 0, "report", ""), "d" * 32, 65534, True,
            source.commit, (TrialAuthorPostimage("docs/approved.md", None, b"checked"),),
        )
        for invalid in (
            replace(exited, child_tree_gone=False),
            replace(exited, source_commit="e" * 40),
            replace(exited, author_uid=1000),
            replace(exited, postimages=(TrialAuthorPostimage(".git/config", None, b"escaped"),)),
        ):
            with self.subTest(invalid=invalid):
                adopt = Mock()
                resolver = bind_trial_author_owner(TrialAuthorOwner(
                    1000, Mock(return_value=source), Mock(return_value=invalid), adopt, Mock(), Mock(),
                ))
                with self.assertRaises(UnconfirmedTurn):
                    resolver("run", original, "fixture")
                adopt.assert_not_called()


    def test_proved_no_start_is_retained_without_adoption(self):
        from unittest.mock import Mock

        original = TrialAuthorOriginal("fixture", "a" * 64, 1, 0, "b" * 32)
        result = OpenCodeProcess(False, None, "", "pre-start refusal")
        source = TrialAuthorSource("c" * 40, (("docs/approved.md", None),))
        adopt = Mock()
        records = {}
        owner = TrialAuthorOwner(1000, Mock(return_value=source), Mock(return_value=result),
                                 adopt, records.get, records.__setitem__)
        self.assertEqual(bind_trial_author_owner(owner)("run", original, "fixture"), result)
        self.assertEqual(bind_trial_author_owner(owner)("status", original, None), result)
        adopt.assert_not_called()
        with self.assertRaises(UnconfirmedTurn):
            bind_trial_author_owner(replace(owner, status=lambda _: None))("run", original, "fixture")
