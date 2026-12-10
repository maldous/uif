from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
import contextlib
import io
import asyncio

from uif.provider_discovery import NormalProviderDiscovery
from uif.stokowski_assessment_site_release import render_site
from uif.stokowski_native_provider_runner import NATIVE_STAGE_POLICIES
from uif.native_model_adapter import Unavailable


REFERENCE = Path(__file__).resolve().parents[2] / "deployments/foo/2026-12-09/assess/ordinary_assessment_site.assess-author-v8.py"


def enrolled_fixture():
    # Deliberately synthetic owner metadata, never production enrollment.
    return REFERENCE.read_bytes().replace(b"OWNER_CREDENTIAL_EPOCH", b"0" * 64).replace(
        b"OWNER_OPENAI_ORG", b"test-org").replace(b"OWNER_OPENAI_PROJECT", b"test-project")


class AssessmentSiteReleaseTests(TestCase):
    def test_project_scope_rejects_account_fields_foreign_project_and_provider_mismatch(self):
        source = enrolled_fixture()
        namespace = {}
        exec(compile(render_site(source, sha256(source).hexdigest()), "successor", "exec"), namespace)
        scope = {"workspace_id": "fixture-workspace", "project_id": "ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0",
                 "repository": "maldous/uif"}
        cases = ({**scope, "account_sha256": "1" * 64}, {**scope, "project_id": "foreign"},
                 {**scope, "workspace_id": ""}, scope)
        for selected in cases:
            with self.subTest(scope=selected):
                class Core:
                    def _load_workflow(self):
                        return []

                    async def _run_worker(self, *args, **kwargs):
                        raise AssertionError("Legacy worker entered")

                with self.assertRaises(ValueError):
                    namespace["install_assessment"](
                        derive=lambda **_: self.fail("No account rights may derive from project scope"),
                        lineage=lambda: SimpleNamespace(**{**scope, "workspace_id": "different-workspace"}),
                        discovery=object(), orchestrator=SimpleNamespace(Orchestrator=Core),
                        publication=object(), project_scope=selected,
                    )
                self.assertFalse(Core._uif_managed_workflow_binding.ready)

    def test_failed_real_site_startup_cannot_leave_legacy_worker_available(self):
        namespace = {}
        source = enrolled_fixture()
        exec(compile(render_site(source, sha256(source).hexdigest()), "successor", "exec"), namespace)

        class Core:
            project_name = "UIF"

            def _load_workflow(self):
                return []

            async def _run_worker(self, *args, **kwargs):
                raise AssertionError("Legacy worker entered after failed site startup")

        with self.assertRaises(ValueError):
            namespace["install_assessment"](
                derive=lambda **_: None,
                lineage=lambda: (_ for _ in ()).throw(FileNotFoundError()),
                discovery=object(), orchestrator=SimpleNamespace(Orchestrator=Core), publication=object(),
            )
        self.assertFalse(Core._uif_managed_workflow_binding.ready)
        with self.assertRaisesRegex(Unavailable, "installation is incomplete"):
            asyncio.run(Core()._run_worker())

    def test_pin_and_reference_refused(self):
        source = REFERENCE.read_bytes()
        with self.assertRaises(ValueError):
            render_site(source, sha256(source).hexdigest())
        with self.assertRaises(ValueError):
            render_site(enrolled_fixture(), "0" * 64)

    def test_replayable_and_no_predecessor_mutation(self):
        source = enrolled_fixture()
        original = REFERENCE.read_bytes()
        output = render_site(source, sha256(source).hexdigest())
        self.assertEqual(output, render_site(source, sha256(source).hexdigest()))
        compile(output, "successor", "exec")
        self.assertEqual(REFERENCE.read_bytes(), original)
        self.assertIn(b"if _free_module is not None else None", output)
        self.assertIn(b"bind_native_assess_original_recovery", output)

    def test_workers_mount_failure_retains_original_observer(self):
        self.test_optional_provider_startup_failure_retains_stock_and_recovery(workers_mount=True)

    def test_double_provider_failure_preserves_independently_enrolled_workers(self):
        self.test_optional_provider_startup_failure_retains_stock_and_recovery(independent_provider=True)

    def test_optional_provider_startup_failure_retains_stock_and_recovery(
            self, workers_mount=False, independent_provider=False):
        source = enrolled_fixture()
        namespace = {}
        exec(compile(render_site(source, sha256(source).hexdigest()), "successor", "exec"), namespace)

        @dataclass(frozen=True)
        class Port:
            owner: object

        route = SimpleNamespace(project_id="ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0",
                                repository="maldous/uif", workspace_id="test-workspace")
        inputs = dict(stock_route=route, credential_epoch=lambda: None, assert_isolated=lambda: None,
                      limit_id="test", max_turn_seconds=10, assessment_peer_uid=999,
                      assessment_binary_matches=lambda: True, prepare_plan_cwd=lambda: None)
        captured = {}

        class Core:
            def _load_workflow(self):
                return []

            async def _run_worker(self, *args, **kwargs):
                raise AssertionError("Legacy worker must not be called")

        orchestration = SimpleNamespace(Orchestrator=Core)

        def commission(base, **kwargs):
            self.assertEqual(kwargs["hosted_routes"], ())
            return replace(base, stock_assessment=Port(base.observe_owner))

        free_source = b"""def mount_owner_model_set(*args, **kwargs):
    raise ValueError('provider feed unavailable')
async def observe_original(*args, **kwargs):
    raise OSError('original remains unavailable')
"""
        if independent_provider:
            free_source = b"""from uif.provider_pool import ProviderRoute
from uif.stokowski_dynamic_roster import ProviderEnrollment, EnrolledModelSource, QualifiedModel
def project(*args):
    raise AssertionError('A startup observation never projects an issue request')
async def reserve(*args):
    raise AssertionError('A startup observation never reserves inference')
def mount_owner_model_set(release, *, roster, uid, credential_epoch, owner_sha):
    owner = release.observe_owner
    route = ProviderRoute('workers-test-assess', 'cloudflare', 'workers-ai', 'fixture-model',
        owner_sha, '2'*64, credential_epoch, '4'*64, owner.workspace_id,
        owner.project_id, owner.repository, frozenset({'assess'}))
    enrollment = ProviderEnrollment(route.provider, route.client, route.client_build_sha256,
        route.account_sha256, route.credential_epoch_sha256, route.workspace_id,
        route.project_id, route.repository, route.roles)
    accept = roster.bind_source(EnrolledModelSource(enrollment, project, None, reserve))
    accept((QualifiedModel(route, object(), 130),), observed_at=100, expires_at=130)
    return release
async def observe_original(*args, **kwargs):
    raise OSError('Fixture original remains unavailable')
"""

        class MissingProviderPath:
            def __init__(self, value):
                self.value = str(value)

            def read_bytes(self):
                if self.value.endswith("stokowski_native_assess_recovery.py"):
                    return b"test-recovery"
                if (workers_mount or independent_provider) and self.value.endswith("stokowski_workers_ai_free_cutoff.py"):
                    return free_source
                raise FileNotFoundError("optional provider absent")

        class Catalogue:
            def __init__(self, **kwargs):
                pass

            async def read(self):
                raise OSError("optional catalogue unavailable")

        real_sha = sha256

        def source_hash(value):
            if value == free_source:
                return SimpleNamespace(hexdigest=lambda: "3ba80b94ed7f054cdd68a5c1318dca4c1dbcf1aff169081c51a4578a595c155a")
            if value == b"test-recovery":
                return SimpleNamespace(hexdigest=lambda: "657e67e2f33f70f3fe203acd3ffa47638f51dff5c7cb82f7ec1942cdffbc60c6")
            return real_sha(value)

        def bind_recovery(*args, **kwargs):
            captured["recovery"] = kwargs

        def install_roster(release, *args, **kwargs):
            captured["release"] = release

        # Project roots stay genuine Paths; only protected provider file reads fail.
        original_path = namespace["Path"]

        def path(value):
            if str(value).startswith(("/opt/", "/etc/")) or str(value).endswith("stokowski_native_assess_recovery.py"):
                return MissingProviderPath(value)
            return original_path(value)

        namespace.update(Path=path, OpenRouterCatalogueReader=Catalogue)
        with patch("uif.stokowski_foo_assessment_site.commission_foo_assessment", commission), patch(
            "uif.stokowski_native_assess_recovery.bind_native_assess_original_recovery", bind_recovery
        ), patch("hashlib.sha256", source_hash), contextlib.redirect_stdout(io.StringIO()) as log:
            count = namespace["install_assessment"](
                derive=lambda **_: self.fail("No unavailable catalogue may derive routes"),
                lineage=lambda: (_ for _ in ()).throw(FileNotFoundError()),
                discovery=NormalProviderDiscovery((), clock=lambda: 100, interval=30, timeout=1),
                orchestrator=orchestration, publication=object(),
                stock_assessment_inputs=None if independent_provider else inputs,
                project_scope={"workspace_id": route.workspace_id, "project_id": route.project_id,
                               "repository": route.repository} if independent_provider else None,
                author_runtime=SimpleNamespace(install_roster=install_roster),
            )
        release = captured["release"]
        self.assertEqual(release.native_stage_policies, dict(NATIVE_STAGE_POLICIES))
        self.assertEqual(release.native_managed_projects, frozenset({"UIF"}))
        self.assertTrue(Core._uif_managed_workflow_binding.ready)
        if independent_provider:
            self.assertIsNone(release.stock_assessment)
            self.assertEqual([row.route.provider for _, row in release.model_roster._current().values()], ["cloudflare"])
            self.assertEqual(release.observe_owner.routes, ())
            self.assertIsNone(release.ordinary_assessment_authority)
        else:
            self.assertIs(release.stock_assessment.owner, release.observe_owner)
        if workers_mount or independent_provider:
            self.assertTrue(callable(captured["recovery"]["workers"]))
        else:
            self.assertIsNone(captured["recovery"]["workers"])
        self.assertIsNone(captured["recovery"]["openai"])
        self.assertEqual(count, 0)
        if independent_provider:
            self.assertIn("Workers Free Assess model-set feed mounted", log.getvalue())
            self.assertIn("OpenRouter assessment lineage unavailable", log.getvalue())
        else:
            self.assertNotIn("feed mounted", log.getvalue())
            self.assertIn("feed unavailable" if workers_mount else "source unavailable", log.getvalue())

    def test_successor_package_pins_are_derived_from_exact_bytes(self):
        source = enrolled_fixture()
        body = b"reviewed mixed-routing successor bytes"
        output = render_site(source, sha256(source).hexdigest(), successor_sources={
            "stokowski_mixed_routing.py": body,
        })
        self.assertIn(sha256(body).hexdigest().encode(), output)
        self.assertNotIn(b"a8bd3c0a9c707cd0bd4aef9d13d1e0156e20845a8000dab2685fd6915c8edcbc", output)
        with self.assertRaises(ValueError):
            render_site(source, sha256(source).hexdigest(), successor_sources={"unknown.py": body})
