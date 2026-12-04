import asyncio
from dataclasses import replace
import os
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
import threading
import unittest

from uif.native_model_adapter import OpenCodeProcess, Unavailable, UnconfirmedTurn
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

            def owner(action, key, prompt):
                if action == "run" and key not in durable:
                    launches.append(prompt)
                    durable[key] = result
                return durable.get(key)

            def server(listener, binding):
                try:
                    with listener.accept()[0] as connection:
                        serve_trial_author(connection, binding, owner)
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
