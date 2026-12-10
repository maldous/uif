from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import Mock, patch

from uif.provider_pool import ProviderRoute, RouteAvailability, select_route
from uif.stokowski_author_work_shape import (
    ApprovedAuthorWorkShape, BOUNDED_TEXT_EDIT, GENERAL_CODING,
)
from uif.stokowski_native_provider_runner import NativeStage
from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner
from uif.stokowski_provider_observer import observe_provider_request


W = "a0f493a0-b39f-4eaf-a9b4-ed11debdf98c"
P = "afb6c7d9-4eff-46eb-a805-99f0cc2edfa0"
I = "aadab0c6-a2a9-4c58-82b6-229e9b6e093f"
ROOT = Path("/native")
REPO = "maldous/uif"


class WorkShapeTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.source = "b" * 40
        self.stage = NativeStage(I, "UIF-42", "investigate", "author", 1, 0,
                                 "a" * 64, "workspace-write", ROOT / "UIF-42")
        self.narrow = ProviderRoute("narrow", "groq", "opencode", "narrow-model", *("c" * 64,) * 4,
                                    W, P, REPO, frozenset({"author"}))
        self.general = replace(self.narrow, route_id="general", model="general-model")
        self.owner = OrdinaryRouteOwner(ROOT, W, P, REPO, "a" * 40, (self.narrow, self.general))
        self.publication = SimpleNamespace(
            _open_scoped_directory=Mock(return_value=10),
            _read_regular_bytes=Mock(side_effect=FileNotFoundError),
            _read_working_source=Mock(return_value={
                "phase": "prepared", "issue_id": I, "scope_sha256": self.stage.scope_sha256, "run": 1,
                "selection": {"repo": REPO, "ref": "refs/heads/develop", "commit": self.source},
            }),
        )

    async def request(self, approval, *, use_hook=True):
        read = Mock(return_value=approval) if use_hook else None
        owner = replace(self.owner, read_author_work_shape=read)
        with patch("uif.stokowski_ordinary_route_owner.os.close"):
            value = await owner.bind(self.publication)(self.stage)
        if read is not None:
            read.assert_called_once_with(self.stage, self.source)
        return value

    def select(self, owner):
        def adapter(route, available):
            return SimpleNamespace(
                route=route,
                project=lambda evidence, request: RouteAvailability(
                    route, request, "available", 4, 15, "f" * 64, True, True, True,
                ),
                capabilities=lambda *_: frozenset({available}),
            )
        snapshot = observe_provider_request(
            self.stage, owner,
            (adapter(self.narrow, BOUNDED_TEXT_EDIT), adapter(self.general, GENERAL_CODING)),
            lambda _: "cached", lambda: 10,
        )
        return select_route(snapshot.request, routes=snapshot.routes,
                            observations=snapshot.observations, now=snapshot.now,
                            owner_paused=False, pending_original=False,
                            registered_clients=snapshot.registered_clients).route

    async def test_existing_gate_is_opt_in_and_does_not_read_assess(self):
        current = await self.request(None, use_hook=False)
        self.assertEqual(current.required_capabilities, frozenset())
        read = Mock(side_effect=AssertionError("Author policy reader cannot be consulted for Assess"))
        route = replace(self.narrow, roles=frozenset({"assess"}))
        owner = replace(self.owner, routes=(route,), read_author_work_shape=read)
        stage = replace(self.stage, stage="assess", role="assess", permission_mode="plan")
        with patch("uif.stokowski_ordinary_route_owner.os.close"):
            self.assertEqual((await owner.bind(self.publication)(stage)).required_capabilities, frozenset())
        read.assert_not_called()

    async def test_only_exact_independent_single_existing_text_edit_selects_narrow(self):
        approval = ApprovedAuthorWorkShape(self.stage, self.source, BOUNDED_TEXT_EDIT,
                                          ("src/main.py",), "src/main.py")
        eligible = await self.request(approval)
        self.assertEqual(eligible.required_capabilities, frozenset({BOUNDED_TEXT_EDIT}))
        self.assertEqual(self.select(eligible), self.narrow)
        for invalid in (None, {"approved_paths": ("src/main.py",)},
                        replace(approval, existing_text_path=None),
                        replace(approval, approved_paths=("src/main.py", "src/other.py")),
                        replace(approval, stage=replace(self.stage, attempt=1)),
                        replace(approval, source_commit="d" * 40),
                        replace(approval, approved_paths=("../outside.py",), existing_text_path="../outside.py")):
            with self.subTest(invalid=invalid):
                required = await self.request(invalid)
                self.assertEqual(required.required_capabilities, frozenset({GENERAL_CODING}))
                self.assertEqual(self.select(required), self.general)

    async def test_managed_author_requires_general_ability_without_independent_narrow_approval(self):
        self.stage = replace(self.stage, managed=True)
        required = await self.request(None, use_hook=False)
        self.assertEqual(required.required_capabilities, frozenset({GENERAL_CODING}))
        self.assertEqual(self.select(required), self.general)
        approved = ApprovedAuthorWorkShape(self.stage, self.source, BOUNDED_TEXT_EDIT,
                                           ("src/main.py",), "src/main.py")
        narrow = await self.request(approved)
        self.assertEqual(narrow.required_capabilities, frozenset({BOUNDED_TEXT_EDIT}))
        self.assertEqual(self.select(narrow), self.narrow)

    async def test_managed_author_role_enrollment_cannot_replace_general_coding_proof(self):
        self.stage = replace(self.stage, managed=True)
        required = await self.request(None, use_hook=False)
        # The narrow route has the Author role and a real availability row,
        # but its independently proved work shape is insufficient for general work.
        self.assertIsNone(self.select(replace(required, enrolled_routes=(self.narrow,))))
        adapter = SimpleNamespace(
            route=self.general,
            project=lambda evidence, request: RouteAvailability(
                self.general, request, "available", 4, 15, "f" * 64, True, True, True,
            ),
            capabilities=None,
        )
        observed = observe_provider_request(
            self.stage, required, (adapter,), lambda _: "cached", lambda: 10,
        )
        self.assertEqual(observed.observations, ())

    async def test_opted_in_author_without_enrolled_route_has_no_configured_fallback(self):
        read = Mock()
        owner = replace(self.owner, routes=(), read_author_work_shape=read)
        self.assertIsNone(await owner.bind(self.publication)(self.stage))
        read.assert_not_called()
