import json
import unittest
from datetime import UTC, datetime
from uuid import uuid4

from uif.ops_admin import (
    CONFIRMATION_SECONDS,
    DEFINITIONS,
    Capability,
    PreparedConfirmation,
    Preview,
    Target,
    admin_catalog,
    validate_arguments,
)
from uif.ops_controls import CONFIRMATIONS


class AdminCatalogTests(unittest.TestCase):
    def test_catalog_covers_existing_controls_and_follow_on_adapter_scope(self):
        catalog = admin_catalog()
        items = {item["capability"]: item for item in catalog["items"]}
        self.assertEqual(set(items), {capability.value for capability in Capability})
        self.assertTrue(CONFIRMATIONS.keys() <= items.keys())
        for action, confirmation in CONFIRMATIONS.items():
            self.assertEqual(
                items[action]["confirmation_endpoint"], f"/api/v1/{confirmation}"
            )
        for action in (
            "recover_stopped_coordinator",
            "reconcile_stopped_coordinator",
            "break_glass_release_rollback",
            "restore_operations_service",
        ):
            self.assertIsNone(items[action]["confirmation_endpoint"])
            self.assertEqual(items[action]["confirmation"], "local_owner_approval")
            self.assertTrue(items[action]["independent_owner_path_required"])
        for action in (
            "propose_evidence_bound_repair",
            "schedule_read_only_health_checks",
        ):
            self.assertTrue(items[action]["destination_read_only"])
        self.assertEqual(len(items), len(catalog["items"]))

    def test_catalog_reports_disconnected_and_has_unique_permissions(self):
        items = admin_catalog()["items"]
        self.assertEqual(
            len(items), len({item["required_permission"] for item in items})
        )
        for item in items:
            with self.subTest(item=item["capability"]):
                self.assertIs(item["connected"], False)
                self.assertIs(item["authorized"], False)
                self.assertIs(item["arguments"]["additionalProperties"], False)
                self.assertIs(item["revision_required"], True)
                self.assertIs(item["preview_required"], True)
                self.assertEqual(
                    item["confirmation_expires_seconds"], CONFIRMATION_SECONDS
                )
                self.assertIs(item["confirmation_one_use"], True)
                for key in (
                    "owner",
                    "target",
                    "receipt",
                    "readback",
                    "risk",
                    "rollback",
                ):
                    self.assertTrue(item[key])
        self.assertEqual(json.loads(json.dumps({"items": items})), {"items": items})
        items[0]["arguments"]["properties"].clear()
        self.assertIn("title", admin_catalog()["items"][0]["arguments"]["properties"])
        with self.assertRaises(TypeError):
            DEFINITIONS[Capability.PAUSE] = None

    def test_preview_confirmation_value_is_not_in_repr(self):
        preview = Preview(
            Capability.DRAIN,
            (),
            Target("coordinator", "a" * 40, "b" * 64),
            "/api/v1/confirm_action",
            datetime(2030, 1, 1, tzinfo=UTC),
            "Close admission while accepted work finishes.",
        )
        prepared = PreparedConfirmation(preview, "private-one-time-value")
        self.assertNotIn("private-one-time-value", repr(prepared))


class AdminArgumentTests(unittest.TestCase):
    def test_issue_draft_uses_native_ids_and_current_defaults(self):
        identity = str(uuid4())
        draft = {
            "project": "project-reference",
            "title": "Prepare a bounded issue",
            "description": "Details\n\twith formatting.",
            "parent": identity,
            "labels": [identity],
            "dependencies": [identity],
        }
        validated = dict(validate_arguments("prepare_issue", draft))
        self.assertEqual(validated["destination"], "github")
        self.assertEqual(validated["priority"], 0)
        self.assertEqual(validated["parent"], identity)
        self.assertEqual(validated["dependencies"], (identity,))
        self.assertEqual(validated["labels"], (identity,))
        draft["labels"].append(str(uuid4()))
        self.assertEqual(validated["labels"], (identity,))
        for changes in (
            {"title": "bad\nline"},
            {"description": "\ud800"},
            {"dependencies": [identity, identity]},
            {"labels": ["display-label"]},
            {"parent": "{" + identity + "}"},
            {"destination": "external"},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_arguments("prepare_issue", draft | changes)

    def test_closed_operations_and_scalar_bounds(self):
        self.assertEqual(validate_arguments("pause_delivery", {}), ())
        for capability, payload in (
            ("run_command", {}),
            ("pause_delivery", {"target": "another-target"}),
            ("prepare_configuration_change", {"debug_minutes": True}),
            ("prepare_configuration_change", {"debug_minutes": 61}),
            ("prepare_configuration_change", {"debug_minutes": "0"}),
            (
                "set_delivery_concurrency_limit",
                {"project": "existing", "max_active": 65},
            ),
            ("extend_provider_cooldown", {"provider_route": "existing", "minutes": 0}),
            (
                "enforce_zero_provider_budget",
                {"provider_route": "existing", "incremental_budget": 1},
            ),
            (
                "enforce_zero_provider_budget",
                {"provider_route": "existing", "incremental_budget": False},
            ),
            ("rotate_machine_credential", {"credential": "a" * 43}),
            ("revoke_browser_session", {"session": "a" * 43}),
            (
                "remove_operator_permission",
                {"operator": "existing", "permission": "grant_admin"},
            ),
            ("disconnect_mcp_route", {"route": "https://external.example"}),
            (
                "schedule_read_only_health_checks",
                {"check": "repair", "interval_minutes": 15, "lifetime_days": 1},
            ),
            (
                "schedule_read_only_health_checks",
                {"check": "archive", "interval_minutes": 14, "lifetime_days": 1},
            ),
            ("repair_operation", {"operation": "retained"}),
            ("reconcile_stopped_coordinator", {"operation": "retained", "start": True}),
        ):
            with (
                self.subTest(capability=capability, payload=payload),
                self.assertRaises(ValueError),
            ):
                validate_arguments(capability, payload)
        self.assertEqual(
            validate_arguments("prepare_configuration_change", {"debug_minutes": 0}),
            (("debug_minutes", 0),),
        )
        self.assertEqual(
            dict(
                validate_arguments(
                    "enforce_zero_provider_budget",
                    {"provider_route": "existing", "incremental_budget": 0},
                )
            )["incremental_budget"],
            0,
        )

    def test_exact_release_archive_and_evidence_bindings(self):
        digest = "b" * 64
        revision = "a" * 40
        valid = {"release_revision": revision, "artifact_sha256": digest}
        self.assertEqual(
            dict(validate_arguments("roll_back_verified_release", valid)), valid
        )
        incident = valid | {"incident": "original-incident"}
        self.assertEqual(
            dict(validate_arguments("break_glass_release_rollback", incident)), incident
        )
        segment = f"1-10-{digest}.jsonl.gz"
        archive = {"segment": segment, "archive_sha256": digest}
        self.assertEqual(
            dict(validate_arguments("verify_archive_retention", archive)), archive
        )
        evidence = {"operation": "original", "evidence_receipt": "private-evidence"}
        self.assertEqual(
            dict(validate_arguments("propose_evidence_bound_repair", evidence)),
            evidence,
        )
        for capability, payload in (
            ("roll_out_verified_release", valid | {"release_revision": "latest"}),
            ("break_glass_release_rollback", valid),
            ("break_glass_release_rollback", incident | {"command": "recovery"}),
            ("restore_operations_service", valid | {"operation": "../other"}),
            ("verify_archive_retention", archive | {"segment": f"../{segment}"}),
            ("record_uat_review", {"criterion": "functional", "verdict": "passed"}),
            ("propose_evidence_bound_repair", evidence | {"execute": True}),
        ):
            with self.subTest(capability=capability), self.assertRaises(ValueError):
                validate_arguments(capability, payload)


if __name__ == "__main__":
    unittest.main()
