import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from uif.ops_controls import (
    Controls,
    CoordinatorControls,
    CoordinatorExecutor,
    EffectReceipt,
    preview_only,
)


class Interruption(BaseException):
    pass


class ControlTests(unittest.TestCase):
    def setUp(self):
        self.workspace = TemporaryDirectory()
        self.addCleanup(self.workspace.cleanup)
        self.directory = Path(self.workspace.name)
        self.now = 10_000
        self.store = Controls(
            self.directory, clock=lambda: self.now, preview_target=self.target
        )

    @staticmethod
    def target(actor, action, args, revision):
        return {"name": action, "revision": revision, "actor": actor}

    def prepare(self, name="shutdown_uif", args=None):
        return self.store.prepare(
            "operator@example.test", name, args or {}, "active-release"
        )

    def confirm(self, preview):
        return self.store.confirm(
            "operator@example.test",
            "confirm_action",
            preview["confirmation"],
            "active-release",
        )

    def test_read_only_preview_has_no_token_or_store_entry(self):
        preview = preview_only(
            "prepare_issue",
            {
                "project": "example",
                "title": "Scoped change",
                "description": "Fix the example.",
            },
            "active-release",
        )
        self.assertEqual(set(preview), {"preview"})
        self.assertEqual(
            preview["preview"]["execution"], "Disabled in read-only deployment"
        )
        self.assertIn("immediate delivery", preview["preview"]["consequence"])
        self.assertEqual(self.store.audit()["items"], [])

    def test_transport_only_persists_pending_and_audit_is_minimal(self):
        arguments = {"operation": "private-operation"}
        preview = self.prepare("prepare_repair", arguments)
        arguments["operation"] = "swapped"
        self.assertEqual(
            preview["preview"]["arguments"]["operation"], "private-operation"
        )
        result = self.store.confirm(
            "operator@example.test",
            "execute_confirmed_repair",
            preview["confirmation"],
            "active-release",
        )
        self.assertEqual(result["state"], "pending")
        self.assertEqual(CoordinatorControls(self.store).drain()["state"], "disabled")
        restored = Controls(self.directory, clock=lambda: self.now).audit()["items"]
        self.assertEqual(restored[0]["id"], result["id"])
        self.assertNotIn("private-operation", str(restored))
        self.assertNotIn(preview["confirmation"], str(restored))
        self.assertEqual((self.directory / "controls.db").stat().st_mode & 0o777, 0o600)

    def test_expiry_revision_actor_and_endpoint_are_fenced(self):
        token = self.prepare()["confirmation"]
        with self.assertRaises(PermissionError):
            self.store.confirm("other", "confirm_action", token, "active-release")
        with self.assertRaises(PermissionError):
            self.store.confirm(
                "operator@example.test",
                "execute_confirmed_repair",
                token,
                "active-release",
            )
        with self.assertRaises(RuntimeError):
            self.store.confirm(
                "operator@example.test", "confirm_action", token, "other-release"
            )
        self.now += 300
        with self.assertRaises(RuntimeError):
            self.store.confirm(
                "operator@example.test", "confirm_action", token, "active-release"
            )

    def test_confirmation_can_only_be_used_once_under_concurrency(self):
        preview = self.prepare()

        def confirm():
            try:
                return self.confirm(preview)["state"]
            except RuntimeError:
                return "reused"

        with ThreadPoolExecutor(max_workers=8) as attempts:
            self.assertCountEqual(
                list(attempts.map(lambda _: confirm(), range(8))),
                ["pending"] + ["reused"] * 7,
            )

    def test_uncertain_original_is_read_back_and_never_reexecuted(self):
        submitted = self.confirm(self.prepare())
        calls = []

        def execute(intent, boundary):
            calls.append(("submit", intent.id))
            boundary()
            raise Interruption()

        def readback(intent):
            calls.append(("read", intent.id))
            return EffectReceipt(intent.id, "observed-original")

        executor = CoordinatorExecutor(lambda *_: True, execute, readback)
        with self.assertRaises(Interruption):
            CoordinatorControls(self.store, executor).drain()
        self.assertEqual(self.store.audit()["items"][0]["state"], "submitted")
        restored = CoordinatorControls(Controls(self.directory), executor)
        self.assertEqual(restored.drain()["state"], "idle")
        alternate = self.prepare("restart_uif")
        with self.assertRaises(RuntimeError):
            self.confirm(alternate)
        result = restored.reconcile(submitted["id"])
        self.assertEqual(result["reference"], "observed-original")
        self.assertEqual(result, restored.reconcile(submitted["id"]))
        self.assertEqual(
            calls, [("submit", submitted["id"]), ("read", submitted["id"])]
        )

    def test_effect_boundary_rechecks_authorization(self):
        accepted = self.confirm(self.prepare())
        checks = []

        def authorize(intent, phase):
            checks.append((intent.id, phase))
            return phase == "prepare"

        def execute(intent, boundary):
            boundary()
            self.fail("Revoked command crossed submission")

        executor = CoordinatorExecutor(authorize, execute, lambda _: None)
        result = CoordinatorControls(self.store, executor).drain()
        self.assertEqual(result["state"], "held")
        self.assertEqual(
            checks, [(accepted["id"], "prepare"), (accepted["id"], "submit")]
        )

    def test_unverified_draft_does_not_become_executable_later(self):
        self.store = Controls(self.directory)
        self.confirm(self.prepare())
        coordinator = CoordinatorControls(
            self.store,
            CoordinatorExecutor(
                lambda *_: True, lambda *_: self.fail("executed"), lambda _: None
            ),
        )
        self.assertEqual(coordinator.drain()["state"], "held")

    def test_private_store_refuses_linked_or_public_files(self):
        public = self.directory / "public"
        public.mkdir(mode=0o755)
        public.chmod(0o755)  # Exercise the intended mode even with an owner-only umask.
        with self.assertRaises(PermissionError):
            Controls(public)
        other = self.directory / "link"
        other.mkdir(mode=0o700)
        (other / "controls.db").symlink_to(self.directory / "controls.db")
        with self.assertRaises(OSError):
            Controls(other)
        (other / "controls.db").unlink()
        (other / "controls.db").hardlink_to(self.directory / "controls.db")
        with self.assertRaises(PermissionError):
            Controls(other)

    def test_strict_arguments_and_unsupported_destination(self):
        for action, args in (
            ("repair", {"operation": "original"}),
            ("prepare_repair", {"operation": "original", "replace": True}),
            ("prepare_configuration_change", {"debug_minutes": True}),
            ("prepare_configuration_change", {"debug_minutes": 61}),
            (
                "prepare_issue",
                {
                    "project": "Demo",
                    "title": "Title",
                    "description": "Body",
                    "destination": "service",
                },
            ),
            (
                "prepare_issue",
                {
                    "project": "Demo",
                    "title": "Title",
                    "description": "Body",
                    "priority": False,
                },
            ),
            ("pause_delivery", {"force": True}),
        ):
            with self.subTest(action=action, args=args), self.assertRaises(ValueError):
                self.prepare(action, args)
