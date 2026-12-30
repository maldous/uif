"""Exercise the managed entrypoint without production adapters or tracker access."""

from contextlib import ExitStack, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from uif import service
from uif.engine import Hold, Journal
from uif.worker import UnexpectedBilling


class StandbyTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.config = self.root / "config"
        self.config.mkdir(mode=0o700)
        self.binding = {"project_id": str(uuid4()), "project_name": "foundation"}
        self.settings = {
            "selectors": {"project_name": "foundation"},
            "publisher": {"repository": "fixture/delivery"},
            "exclusive_custody": True,
            "scope_terms": ["legacy project hint"],
            "other_scopes": ["legacy sibling hint"],
        }
        self.write("binding.json", self.binding)
        self.state = self.root / "state"
        journal = Journal(self.state, self.settings | {"binding": self.binding}, bootstrap=True)
        try:
            cutoff = "2026-01-01T00:00:00+00:00"
            journal.activate({"server_time": cutoff, "cursor": cutoff, "existing_ids": []})
            self.generation = journal.generation
        finally:
            journal.close()
        self.source = {"commit": "fixture-release"}
        self.settings_adapter = Mock(side_effect=lambda: (self.settings.copy(), Mock(repository="fixture/delivery")))
        self.credential = Mock(side_effect=AssertionError("Unexpected credential read"))
        self.enterContext(patch.multiple(service, ROOT=self.state, CONFIG=self.config,
                                        configuration=self.settings_adapter,
                                        release=Mock(return_value=self.source),
                                        exclusive=Mock(), credential=self.credential))
        self.enterContext(redirect_stdout(StringIO()))

    def write(self, name, data):
        path = self.config / name
        path.write_text(json.dumps(data))
        path.chmod(0o600)

    def test_default_standby_starts_observer_without_reading_provider_or_tracker_credentials(self):
        stop = Event()
        stop.set()
        with ExitStack() as stack:
            listener = stack.enter_context(patch("uif.ops_runtime.Listener")).return_value
            stack.enter_context(patch.object(service, "Event", return_value=stop))
            stack.enter_context(patch.object(service.signal, "signal"))
            notify = stack.enter_context(patch.object(service, "notify"))
            engine = stack.enter_context(patch.object(service, "Engine"))
            tracker = stack.enter_context(patch.object(service, "LinearClient"))
            service.run("serve")
        notify.assert_called_once_with(b"READY=1\nSTATUS=Standby, Linear intake and delivery disabled")
        listener.start.assert_called_once_with(
            self.config / "operations.json", self.state, self.source["commit"],
            self.binding, "fixture/delivery", standby=True,
        )
        listener.close.assert_called_once()
        engine.assert_not_called()
        tracker.assert_not_called()
        self.credential.assert_not_called()
        report = service.status(self.state)
        self.assertEqual(report["activation"][0], self.generation)
        self.assertEqual(report["activation"][4], 0)
        self.assertEqual(report["last_event"]["outcome"], "standby")
        self.assertEqual(report["active"], [])

    def test_standby_preflight_is_local_and_enrollment_and_activation_are_held(self):
        self.assertEqual(service.run("check")["mode"], "standby")
        for command in ("enroll", "activate"):
            with self.subTest(command=command), self.assertRaises(Hold):
                service.run(command)
        self.credential.assert_not_called()

    def test_standby_reconfiguration_preserves_generation_without_adapter_access(self):
        initial = self.settings.copy()
        self.write("delivery.previous.json", initial)
        self.settings["intake_enabled"] = False
        self.settings.pop("scope_terms")
        self.settings.pop("other_scopes")
        receipt = service.run("reconfigure")
        self.assertEqual(receipt["generation"], self.generation)
        self.assertEqual(service.run("check")["generation"], self.generation)
        self.credential.assert_not_called()

    def test_cli_provider_honors_a_durable_billing_hold_before_activation(self):
        state = self.root / "before-activation"
        with patch.multiple(service, ROOT=state, credential=Mock(return_value="fixture")):
            self.assertFalse(service.billing_hold_active(state))
            first = service.openrouter(lambda _: None, deferred=())
            with patch("uif.worker._OPENROUTER_BILLING_HOLD", Event()):
                first.report_billing_hold()
            raw = (state / "openrouter-billing-hold").read_bytes()
            service.hold_billing(state)
            self.assertEqual((state / "openrouter-billing-hold").read_bytes(), raw)
            with patch("uif.worker._OPENROUTER_BILLING_HOLD", Event()), patch(
                "uif.worker.http.client.HTTPSConnection"
            ) as transport:
                second = service.openrouter(lambda _: None, deferred=())
                with self.assertRaises(UnexpectedBilling):
                    second.probe()
                transport.assert_not_called()
        self.assertFalse((state / "state.db").exists())
