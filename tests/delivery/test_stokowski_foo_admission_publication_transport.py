from dataclasses import replace
from pathlib import Path
import os
import socket
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_foo_admission_publication_transport import (
    ControlProcessIdentity, bind_control_publication_read, bind_control_systemd_identity,
    bind_foo_publication_control_client,
)
from uif.stokowski_writable_native_admission import WritableNativeAuthorAdmission
import test_stokowski_control_normal_delivery as fixtures

MODULE = "uif.stokowski_foo_admission_publication_transport"


class AdmissionPublicationTransportTest(TestCase):
    def setUp(self):
        f = fixtures.NormalDeliveryControlTest()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.hint, self.plan = f.p.hint, f.p.approved
        self.release = "a"*64
        self.admission = WritableNativeAuthorAdmission("UIF", "FIX-1",
            replace(f.p.assignment, expected_grant_sha256=digest(self.plan.grant.body()["grant"])),
            Path("/workspace/FIX-1"), (1, 2), ("proof.md",), "f"*64)
        self.read = Mock(return_value=self.admission)
        self.policy = Mock(return_value=self.plan)
        self.process = ControlProcessIdentity(os.getpid(), "1"*32)

    def exchange(self, *, processes=None, approved=None, serving_release=None):
        folder = Path(self.enterContext(TemporaryDirectory()))
        endpoint = OwnerEndpoint(folder / "control.sock", 983)
        event = Mock(side_effect=processes) if processes is not None else Mock(return_value=self.process)
        serve = bind_control_publication_read(control_uid=983,
            release_sha256=serving_release or self.release, read_approved_plan=self.policy, read_original=self.read)
        errors = []
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
            listener.bind(str(endpoint.path))
            listener.listen(1)
            listener.settimeout(1)

            def owner():
                try:
                    connection, _ = listener.accept()
                    serve(connection)
                except Exception as err:
                    errors.append(err)

            thread = Thread(target=owner)
            thread.start()
            # The test keeps both roles in an isolated same-UID process.
            # Only kernel UID projection is substituted; the socket, PID,
            # request binding, and observed invocation are exercised.
            fake_os = SimpleNamespace(geteuid=lambda: 983, getresuid=lambda: (0, 0, 0))
            import struct
            with patch(MODULE + ".os", fake_os), patch(MODULE + "._peer_equals") as peer, patch(
                    MODULE + ".struct", SimpleNamespace(unpack=lambda _fmt, raw:
                        (struct.unpack("iII", raw)[0], 983, 0))):
                try:
                    read = bind_foo_publication_control_client(endpoint=endpoint, release_sha256=self.release,
                                                              observe_control_process=event)
                    result = read(self.hint, approved or self.plan)
                except (Hold, OSError) as error:
                    result = error
                finally:
                    thread.join(2)
                peer.assert_called_once()
                self.assertEqual(peer.call_args.args[1], 0)
        self.assertFalse(thread.is_alive())
        return result, errors

    def test_control_original_has_a_bounded_multiread_budget(self):
        from uif.stokowski_cloudflare.ordinary_owner_transport import _read_deadline

        with patch(MODULE + "._read_deadline", wraps=_read_deadline) as bounded:
            result, errors = self.exchange()
        self.assertEqual(errors, [])
        self.assertEqual(result, self.admission)
        self.assertCountEqual([call.args[1] for call in bounded.call_args_list], [10, 60])
        with self.assertRaises(Hold):
            bind_foo_publication_control_client(endpoint=OwnerEndpoint(Path("/tmp/control"), 983),
                release_sha256=self.release, observe_control_process=Mock(), timeout=61)

    def test_existing_control_original_round_trips_over_unix_socket(self):
        result, errors = self.exchange()
        self.assertEqual(errors, [])
        self.assertEqual(result, self.admission)
        self.read.assert_called_once_with(self.hint, self.plan)

    def test_process_change_and_publisher_plan_change_refuse(self):
        different = replace(self.process, invocation="2"*32)
        result, errors = self.exchange(processes=[self.process, different])
        self.assertEqual(errors, [])
        self.assertRegex(str(result), "control_changed")
        plan = replace(self.plan, approved_paths=("other.md",))
        result, errors = self.exchange(approved=plan)
        self.assertEqual(errors, [])
        self.assertRegex(str(result), "publication_reply")

    def test_systemd_identity_requires_an_active_exact_invocation(self):
        with patch(MODULE + ".subprocess.check_output",
                   return_value="MainPID=42\nInvocationID=" + "a"*32 + "\nActiveState=active\n") as status:
            observe = bind_control_systemd_identity("foo-control.service")
            self.assertEqual(observe(), ControlProcessIdentity(42, "a"*32))
            self.assertEqual(status.call_args.args[0][:3], ["/usr/bin/systemctl", "show", "foo-control.service"])
            status.return_value = "MainPID=0\nInvocationID=\nActiveState=inactive\n"
            with self.assertRaises(Hold):
                observe()
        with self.assertRaises(Hold):
            bind_control_systemd_identity("--invalid.service")

    def test_wrong_release_never_reads_admission(self):
        _, errors = self.exchange(serving_release="c"*64)
        self.assertEqual(len(errors), 1)
        self.assertRegex(str(errors[0]), "publication_request")
        self.read.assert_not_called()
