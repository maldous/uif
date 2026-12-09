import hashlib
import importlib.util
import json
import os
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
import unittest


PATH = Path(__file__).resolve().parents[2] / "tools/delivery/inspect_foo_author_startup.py"
SPEC = importlib.util.spec_from_file_location("inspect_foo_author_startup", PATH)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class FooAuthorStartupObservationTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.stage = base / "stage"
        self.maintenance = base / "maintenance"
        self.runtime = base / "runtime"
        self.selection = base / "selection.json"
        self.owner = self.maintenance / MODULE.SITE
        self.bridge = self.stage / MODULE.SITE_DIR / MODULE.BRIDGE
        self.bridge.parent.mkdir(parents=True)
        self.maintenance.mkdir()
        (self.runtime / "native").mkdir(parents=True)
        (self.runtime / "control").mkdir()
        self.bridge.write_text("raise RuntimeError('must not execute bridge')\n")
        self.bridge.chmod(0o644)

    @staticmethod
    def pin(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def set_pins(self, *, site=None, bridge=None):
        launcher = self.stage / "launch.py"
        launcher.write_text(
            "raise RuntimeError('must not execute launcher')\n"
            f"_author_site_pin = {site!r}\n"
            "if _author_site_pin is not None:\n"
            f"    if _CHash.sha256(_CRaw(_bridge_path, 131072)).hexdigest() != {bridge!r}:\n"
            "        raise ValueError('bridge differs')\n"
        )
        launcher.chmod(0o644)
        self.selection.write_text(json.dumps({
            "schema": MODULE.SELECTOR_SCHEMA, "unit": "stokowski-foo.service",
            "mode": "normal", "stage": str(self.stage), "launcher_sha256": self.pin(launcher),
        }))
        self.selection.chmod(0o644)

    def observe(self):
        return MODULE.inspect(stage=self.stage, maintenance=self.maintenance,
                              selection=self.selection, runtime=self.runtime, owner=os.getuid())

    def test_unarmed_with_unpinned_bridge_and_socket_nodes_not_live_attestation(self):
        self.set_pins()
        with socket.socket(socket.AF_UNIX) as listener:
            listener.bind(str(self.runtime / "control/author-settlement.sock"))
            obs = self.observe()
        self.assertEqual(obs["startup"], "unarmed")
        self.assertEqual(obs["bridge"], "present-unpinned")
        self.assertEqual(obs["owner_site"], "absent")
        self.assertEqual(obs["socket_nodes"]["control_author_settlement"], "socket-node")
        self.assertEqual(obs["socket_nodes"]["native_author_root"], "absent")
        self.assertEqual(obs["provider_enrollment"], "not-checked")
        self.assertEqual(obs["attempt_writable_grant"], "not-checked")

    def test_known_pinned_shape_does_not_execute_any_code(self):
        self.owner.write_text("raise RuntimeError('secret-string-never-emitted')\n"
                              "def build_author_ports(**kwargs): pass\n")
        self.owner.chmod(0o644)
        self.set_pins(site=self.pin(self.owner), bridge=self.pin(self.bridge))
        result = self.observe()
        self.assertEqual(result["startup"], "pins-matched-not-live-verified")
        self.assertEqual(result["owner_site"], "pin-matched")
        self.assertNotIn("secret-string", json.dumps(result))
        self.bridge.write_text("raise RuntimeError('different revision')\n")
        self.assertEqual(self.observe()["startup"], "pinned-material-incomplete")
        self.assertEqual(self.observe()["bridge"], "pin-mismatch")

    def test_unsafe_owner_and_owner_contract_missing_are_distinct(self):
        self.owner.write_text("def unsupported_factory(): pass\n")
        self.owner.chmod(0o644)
        self.set_pins(site=self.pin(self.owner), bridge=self.pin(self.bridge))
        self.assertEqual(self.observe()["owner_site"], "owner-contract-missing")
        self.owner.chmod(0o666)
        self.assertEqual(self.observe()["owner_site"], "unreadable-or-unsafe")
        self.owner.unlink()
        self.owner.symlink_to(self.bridge)
        self.assertEqual(self.observe()["owner_site"], "unreadable-or-unsafe")

    def test_mixed_pins_or_changed_launcher_never_count_as_configured(self):
        self.set_pins(site="a" * 64)
        self.assertEqual(self.observe()["startup"], "unknown")
        (self.stage / "launch.py").write_text("pass")
        self.assertEqual(self.observe()["selection"], "unverified")
        self.assertEqual(self.observe()["bridge"], "unchecked")


if __name__ == "__main__":
    unittest.main()
