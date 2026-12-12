from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from uif.handoff_store import Hold
from uif.stokowski_cloudflare import author_terminal_lifecycle as lane
from uif.stokowski_cloudflare import ordinary_control_launch as control
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_cloudflare.ordinary_role_assembly import AUTHOR_SETTLEMENT_SCHEMA, EnrolledAssembly
from uif.stokowski_writable_author_runtime import WritableAuthorRuntime


class NativeAuthorLifecycleTest(unittest.TestCase):
    def setUp(self):
        self.owner = SimpleNamespace(project_name="UIF")
        self.composition = SimpleNamespace(remote=Mock())
        self.runtime = WritableAuthorRuntime(Mock(), Mock(), Mock(), Mock())
        self.mount_args = dict(composition=self.composition, owner=self.owner, author_runtime=self.runtime,
                               resolve_terminal_route=Mock(), release_sha256="a" * 64)
        self.enterContext(patch.object(lane.os, "getpid", return_value=17))
        self.enterContext(patch.object(lane.os, "getuid", return_value=1000))
        self.enterContext(patch.object(lane.os, "geteuid", return_value=1000))

    def test_both_distinct_peers_get_the_same_independent_reader(self):
        order = []
        @contextmanager
        def serving(_handler):
            order.append("control")
            try:
                yield
            finally:
                order.append("close-control")
        @contextmanager
        def serving_root(endpoint, _handler, mode):
            self.assertEqual((endpoint, mode), (lane.NATIVE_AUTHOR_ROOT, 0o600))
            order.append("root")
            try:
                yield
            finally:
                order.append("close-root")
        with (
            patch.object(lane, "_native_pid", return_value=17),
            patch.object(lane, "_serve_control_observer", serving),
            patch.object(lane, "_serve", serving_root),
            patch.object(lane, "bind_native_author_original") as build,
            patch.object(lane, "bind_native_author_observation_ingress") as ingress,
            lane.mount_foo_native_author_observers(**self.mount_args),
        ):
            self.assertEqual(order, ["control", "root"])
            first, second = (row.kwargs for row in ingress.call_args_list)
            self.assertEqual([(v["caller_uid"], v["endpoint"]) for v in (first, second)],
                             [(983, lane.NATIVE_AUTHOR_CONTROL), (0, lane.NATIVE_AUTHOR_ROOT)])
            self.assertIs(first["observe"], second["observe"])
            self.assertIs(build.call_args.kwargs["resolve_author_admission"],
                          self.runtime.resolve_author_admission)
        self.assertEqual(order, ["control", "root", "close-root", "close-control"])

    def test_wrong_native_pid_never_starts_listener(self):
        with patch.object(lane, "_native_pid", return_value=18), patch.object(
                lane, "bind_native_author_observation_ingress") as ingress, self.assertRaisesRegex(Hold, "owner"):
            with lane.mount_foo_native_author_observers(**self.mount_args):
                self.fail("unexpected Native mounting")
            ingress.assert_not_called()


class ControlAuthorLaneTest(unittest.TestCase):
    def test_additive_enrolled_lane_keeps_existing_ports_and_rejects_another_socket(self):
        ports = {"admission": 1000, "completion": 1000, "review-ready": 883,
                 "assess-wake": 1000, "author-settlement": 1000}
        root = lane.CONTROL_AUTHOR_SETTLEMENT.parent
        paths = tuple((name, OwnerEndpoint(root / (name + ".sock"), 983)) for name in ports)
        binding = SimpleNamespace(
            control_uid=983, native_uid=1000, reviewer_uid=883, release_binding_sha256="a" * 64,
            installation_sha256="b" * 64, assess_wake_ingress=Mock(), review_ready_ingress=Mock(),
            author_settlement_ingress=Mock(), completion_ingress=Mock(), recovery_tick=Mock(),
            normal_admission_mount=None)
        assembly = EnrolledAssembly("control", 983, 975, "a" * 64, "b" * 64, paths,
                                    AUTHOR_SETTLEMENT_SCHEMA, tuple(ports.items()))
        with patch.object(control, "build_control_admission", return_value=Mock()) as build:
            mounted, recovery = control.build_control_role_ports(assembly=assembly, binding=binding)
            self.assertEqual(set(mounted), set(ports))
            self.assertIs(mounted["author-settlement"], binding.author_settlement_ingress)
            self.assertIs(mounted["assess-wake"], binding.assess_wake_ingress)
            self.assertIs(recovery, binding.recovery_tick)
            build.assert_called_once_with(binding, mount_assess_admin=True)
            bad = replace(assembly, endpoints=paths[:-1] +
                          (("author-settlement", OwnerEndpoint(Path("/tmp/rogue.sock"), 983)),))
            with self.assertRaisesRegex(Hold, "author_settlement_control_binding"):
                control.build_control_role_ports(assembly=bad, binding=binding)
