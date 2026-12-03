import unittest

from uif.opencode_catalogue import (
    catalogue_diagnostic,
    normalize_opencode_catalogue,
    opencode_catalogue_adapter,
)


def model(provider, model_id, *, enabled=True, status="active", kind="chat", cost=None,
          inputs=("text",)):
    return {
        "providerID": provider,
        "modelID": model_id,
        "enabled": enabled,
        "status": status,
        "type": kind,
        "cost": ([{"input": 0, "output": 0, "cache": {"read": 0, "write": 0}}]
                 if cost is None else cost),
        "capabilities": {"input": list(inputs), "output": ["text"]},
    }


def catalogue(*rows):
    return {"location": "local", "data": list(rows)}


class OpenCodeCatalogueTests(unittest.TestCase):
    def test_dynamic_backend_and_model_ids_are_visible_without_an_allowlist(self):
        rows = normalize_opencode_catalogue(catalogue(
            model("new-backend", "unseen-model:free", inputs=("text", "image", "audio", "video")),
            model("other_backend", "pdf-reader", inputs=("text", "pdf")),
        ))
        self.assertEqual(tuple(row.identity for row in rows), (
            "new-backend/unseen-model:free", "other_backend/pdf-reader",
        ))
        first, second = rows
        self.assertEqual(first.advertised_input, frozenset(("text", "image", "audio", "video")))
        self.assertEqual(first.usable_attachments, frozenset(("text", "image")))
        self.assertEqual(second.usable_attachments, frozenset(("text", "pdf")))
        self.assertTrue(first.free)

    def test_catalogue_change_adds_and_removes_visible_free_models(self):
        first = catalogue_diagnostic(catalogue(
            model("backend-a", "old:free"), model("backend-b", "metered", cost=[{
                "input": 1, "output": 0, "cache": {"read": 0, "write": 0},
            }]),
        ))
        second = catalogue_diagnostic(catalogue(model("backend-c", "new:free")))
        self.assertEqual(first["free_model_ids"], ("backend-a/old:free",))
        self.assertEqual(second["free_model_ids"], ("backend-c/new:free",))
        self.assertEqual(first["dispatch_hold"], "metadata-only-no-account-quota-sender-evidence")
        self.assertIsNone(first["account_observation"])

    def test_disabled_and_malformed_cost_rows_never_become_free(self):
        rows = normalize_opencode_catalogue(catalogue(
            model("backend", "disabled:free", enabled=False),
            model("backend", "bad-cost:free", cost=[{"input": 0, "output": 0, "cache": {"read": "0", "write": 0}}]),
        ))
        self.assertEqual({row.model_id: (row.state, row.cost_state, row.free) for row in rows}, {
            "disabled:free": ("disabled", "zero", False),
            "bad-cost:free": ("active", "malformed", False),
        })
        diagnostic = catalogue_diagnostic(catalogue(
            model("backend", "disabled:free", enabled=False),
            model("backend", "bad-cost:free", cost=[]),
        ))
        self.assertEqual(diagnostic["free_model_ids"], ())

    def test_malformed_identity_or_envelope_is_rejected(self):
        for payload in (
            {}, {"location": "local", "data": [model("backend", "x"), "bad"]},
            catalogue(model("backend", "x"), model("backend", "x")),
            catalogue(model("bad backend", "x")),
            catalogue(model("backend/subroute", "x")),
        ):
            with self.subTest(payload=payload):
                with self.assertRaises(ValueError):
                    normalize_opencode_catalogue(payload)

    def test_metadata_adapter_is_diagnostic_only(self):
        adapter = opencode_catalogue_adapter(read=None)
        self.assertEqual(adapter.route_id, "opencode-catalogue")
        self.assertIsNone(adapter.read)
        rendered = adapter.describe(catalogue(model("backend", "dynamic:free")), now=0)
        self.assertEqual(rendered["free_model_ids"], ("backend/dynamic:free",))
        self.assertEqual(rendered["dispatch_hold"], "metadata-only-no-account-quota-sender-evidence")


if __name__ == "__main__":
    unittest.main()
