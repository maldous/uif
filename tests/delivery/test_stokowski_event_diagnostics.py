"""Check the actual bounded event sink, including cross-peer correlation."""

import ast
import json
import unittest
from hashlib import sha256
from pathlib import Path
from time import monotonic
from unittest.mock import patch

from uif import stokowski_diagnostics as diagnostics
from uif import stokowski_foo_metadata_owner as metadata
from uif.handoff_store import Hold
from uif.stokowski_cloudflare import ordinary_workspace_transport as workspace


class DiagnosticEmissionTests(unittest.TestCase):
    def test_reconciliation_and_workspace_reasons_reach_the_sink(self):
        with patch.object(diagnostics, "_SEEN", diagnostics.OrderedDict()):
            with self.assertLogs("uif.native.observation", level="INFO") as logs:
                started = monotonic()
                request = b"protected fixture body"
                operation = sha256(request).hexdigest()
                metadata.FooMetadataOwner._diagnostic(
                    "observed", "metadata_heads_match", started, operation=operation)
                metadata.FooMetadataOwner._diagnostic(
                    "hold", metadata._reason(Hold("foo_plan_adoption_source_grant"),
                                             "metadata_adoption_refused"),
                    started, operation=operation)
                metadata.FooMetadataOwner._diagnostic(
                    "hold", metadata._reason(Hold("protected fixture body"),
                                             "metadata_adoption_refused"),
                    started, operation=operation)
                workspace._diagnostic("hold", "workspace_peer_refused", started, request)
                workspace._diagnostic("eof", "workspace_eof", started, request)
                workspace._diagnostic("invalid_response", "workspace_invalid_json", started, request)
                workspace._diagnostic("observed", "workspace_retained", started, request)
                workspace._diagnostic("hold", "protected fixture body", started, request)
            events = [json.loads(record.getMessage()) for record in logs.records]
        self.assertEqual([item['reason'] for item in events], [
            "metadata_heads_match", "foo_plan_adoption_source_grant", "metadata_adoption_refused",
            "workspace_peer_refused", "workspace_eof", "workspace_invalid_json", "workspace_retained"])
        self.assertTrue(all(item["operation"] == operation for item in events))
        self.assertNotIn("protected fixture body", str(events))

    def test_literal_handoff_diagnostics_are_not_silently_dropped(self):
        root = Path(diagnostics.__file__).parent
        allowed = (diagnostics._ROLES, diagnostics._STAGES,
                   diagnostics._OUTCOMES, diagnostics._REASONS)
        for file in root.rglob("*.py"):
            text = file.read_text()
            if "record_diagnostic(" not in text:
                continue
            for call in ast.walk(ast.parse(text)):
                if not isinstance(call, ast.Call) or getattr(call.func, "id", None) != "record_diagnostic":
                    continue
                for arg, choices in zip(call.args, allowed):
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                        self.assertIn(arg.value, choices, f"{file.name}:{call.lineno}")
        for source in (metadata, workspace):
            tree = ast.parse(Path(source.__file__).read_text())
            for call in ast.walk(tree):
                if not isinstance(call, ast.Call) or len(call.args) < 2:
                    continue
                if getattr(call.func, "id", getattr(call.func, "attr", None)) != "_diagnostic":
                    continue
                for arg, choices in zip(call.args[:2], allowed[2:]):
                    if isinstance(arg, ast.Constant):
                        self.assertIn(arg.value, choices, f"{source.__name__}:{call.lineno}")
        self.assertFalse(metadata._OWNER_REFUSALS - diagnostics._REASONS)
