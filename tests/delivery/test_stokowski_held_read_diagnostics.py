"""Held-read diagnostic selection is bounded and preserves request redaction."""
from hashlib import sha256
import json
from time import monotonic
import unittest
from unittest.mock import patch

from uif import stokowski_diagnostics as diagnostics
from uif import stokowski_foo_normal_startup as startup
from uif.handoff_store import Hold


class HeldReadDiagnosticsTests(unittest.TestCase):
    def test_known_held_read_contract_codes_remain_typed(self):
        raw = b"protected-held-read-request"
        for reason in (
                "foo_held_activity_future", "foo_held_native_retained_slots",
                "foo_isolated_startup_custody", "foo_held_startup_custody",
                "foo_held_installer_journal_binding", "effect_reader_manager_unavailable"):
            with self.subTest(reason=reason), patch.object(startup, "record_diagnostic") as diagnostic:
                with self.assertRaisesRegex(Hold, reason):
                    startup._read_route("held_read", lambda *_: (_ for _ in ()).throw(Hold(reason)),
                                        object(), raw, {"accepted": True})
            args, kwargs = diagnostic.call_args
            self.assertEqual(args[:4], ("native", "held_read", "hold", reason))
            self.assertEqual(kwargs["operation"], sha256(raw).hexdigest())

    def test_unknown_held_read_hold_remains_redacted(self):
        raw = b"protected-held-read-request"
        secret = "not-an-allowlisted-contract-code"
        with patch.object(startup, "record_diagnostic") as diagnostic:
            with self.assertRaisesRegex(Hold, secret):
                startup._read_route("held_read", lambda *_: (_ for _ in ()).throw(Hold(secret)),
                                    object(), raw, {"accepted": True})
        args, kwargs = diagnostic.call_args
        self.assertEqual(args[:4], ("native", "held_read", "hold", "workspace_server_refused"))
        self.assertEqual(kwargs["operation"], sha256(raw).hexdigest())
        self.assertNotIn(secret, repr(diagnostic.call_args))

    def test_sender_receiver_helper_binds_only_verified_digest_parent(self):
        operation = sha256(b"child-frame").hexdigest()
        parent = sha256(b"parent-frame").hexdigest()
        with patch.object(diagnostics, "_SEEN", diagnostics.OrderedDict()):
            with self.assertLogs("uif.native.observation", level="INFO") as logs:
                with diagnostics.held_read_parent(parent):
                    diagnostics.held_read_diagnostic("probe", "authenticated", "response_verified",
                                                     monotonic(), operation=operation)
                diagnostics.held_read_diagnostic("feed", "unavailable", "not-a-contract-code",
                                                 monotonic(), operation=operation,
                                                 parent="protected-parent-input", error=OSError())
        events = [json.loads(item.getMessage()) for item in logs.records]
        self.assertEqual(events[0]["operation"], operation)
        self.assertEqual(events[0]["parent"], parent)
        self.assertEqual(events[1]["reason"], "workspace_server_refused")
        self.assertNotIn("parent", events[1])
        self.assertNotIn("protected-parent-input", str(events))
