"""Generic owner-bound route checks against the native RouteBinding JSON shape."""
import hashlib
import json
import os
import runpy
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


M = runpy.run_path(str(Path(__file__).with_name("opencode")))
OWNER = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
UID = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
OTHER_UID = "eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee"
TEAM = "53f584e7-70a1-4b1e-b982-b815210e47d4"
PROJECT = "cccccccc-cccc-cccc-cccc-cccccccccccc"
REPO = "https://github.com/example/new-project.git"
IDENTIFIER = "NOVA-47"


class GenericOwnerRoute(unittest.TestCase):
    def test_fresh_launcher_never_uses_a_no_policy_workspace(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            launcher = base / "opencode"
            launcher.write_bytes(Path(__file__).with_name("opencode").read_bytes())
            launcher.chmod(0o700)
            common = {"HOME": str(base / "home"), "PATH": "/usr/bin:/bin"}
            for env, message in (
                    (common, "fresh launcher requires an installed route enrollment"),
                    ({**common, "ITERVOX_ROUTE_KEY": "unlisted"},
                     "trusted route enrollment file is required")):
                result = subprocess.run(
                    ["/usr/bin/python3", str(launcher), "--version"], env=env,
                    text=True, capture_output=True, timeout=10)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)

    def test_direct_native_route_binding_allows_new_project_and_rejects_non_native_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            registry = base / "registry"
            registry.mkdir(mode=0o700)
            route = dict(team=TEAM, project=PROJECT, repository=REPO, base="develop",
                         root=str(base / "workspaces"), staging=str(base / "outgoing.git"),
                         source_owner_id=OWNER, source_paths=["docs/generic.md"], source_roots=[],
                         source_registry_root=str(registry), editable_roots=[], issue_scopes={},
                         reviewer_profile="", source_explicit_repository=True, ordinary_public=True,
                         route_key="new-project")
            authority = dict(owner_id=OWNER, issue_id=UID, team_id=TEAM, project_id=PROJECT,
                             repository=REPO, public=True, ordinary_source=True,
                             description_sha256="a" * 64, paths=["docs/generic.md"])
            native_route = dict(key="new-project", team_id=TEAM, project_id=PROJECT,
                                clone_url=REPO, base_branch="develop", root=route["root"],
                                staging_url=route["staging"], source_owner_id=OWNER,
                                source_paths=["docs/generic.md"], source_roots=[],
                                source_explicit_repository=True, private_stage=True,
                                public_source=True, source_correction=True,
                                post_model_recovery=True, precedes_route_key="fallback-project")
            record = dict(issue_id=UID, identifier=IDENTIFIER,
                          branch_name="feature/nova-47-delivery", route=native_route,
                          source_authority=authority)
            path = registry / ("route-" + hashlib.sha256(UID.encode()).hexdigest() + ".json")

            def write(value):
                path.write_text(json.dumps(value))
                path.chmod(0o600)

            write(record)
            env = dict(ITERVOX_ROUTE_KEY="new-project", ITERVOX_ROUTE_BRANCH=record["branch_name"],
                       ITERVOX_ROUTE_SOURCE_AUTHORITY=json.dumps(authority))
            with patch.dict(os.environ, env, clear=True), patch.object(Path, "cwd", return_value=base / IDENTIFIER):
                self.assertEqual(M["owner_bound_paths"](route, UID), authority)
                # An ordinary dynamic source is never inferred from project or
                # repository identity: the installed route has to grant it.
                for grant in (None, False):
                    denied = dict(route)
                    if grant is None:
                        denied.pop("ordinary_public")
                    else:
                        denied["ordinary_public"] = grant
                    with self.subTest(ordinary_public=grant), self.assertRaises(SystemExit):
                        M["owner_bound_paths"](denied, UID)
                self.assertEqual(M["verify_owner_original"](route, authority), record)
                write(dict(record, route=dict(native_route, clone_url="https://github.com/example/other.git")))
                with self.assertRaises(SystemExit):
                    M["verify_owner_original"](route, authority)
                write(dict(record, route=dict(native_route, unsupported_native_field=True)))
                with self.assertRaises(SystemExit):
                    M["verify_owner_original"](route, authority)
                write(dict(record, route=dict(native_route, private_stage=1)))
                with self.assertRaises(SystemExit):
                    M["verify_owner_original"](route, authority)
                write(dict(record, route=dict(native_route, precedes_route_key="new-project")))
                with self.assertRaises(SystemExit):
                    M["verify_owner_original"](route, authority)
                write(dict(record, identifier="UIF-not-a-number"))
                with self.assertRaises(SystemExit):
                    M["verify_owner_original"](route, authority)

    def test_native_model_endpoint_uses_native_generic_identifier_grammar(self):
        env = dict(ITERVOX_MODEL_TURN_TOKEN="fixture-token",
                   ITERVOX_MODEL_TURN_URL="http://127.0.0.1:12345/api/v1/agent-actions/NOVA-47/trusted-model-turn")
        with patch.dict(os.environ, env, clear=True):
            turn = M["NativeModelTurn"](b"fixture", ["run"])
            self.assertEqual(json.loads(turn.body), {"prompt": "fixture", "session": ""})
        env["ITERVOX_MODEL_TURN_URL"] = "http://127.0.0.1:12345/api/v1/agent-actions/NOVA-x/trusted-model-turn"
        with patch.dict(os.environ, env, clear=True):
            with self.assertRaises(SystemExit):
                M["NativeModelTurn"](b"fixture", ["run"])

    def test_dynamic_route_uses_its_reviewed_team_not_static_uif_team(self):
        team = "dddddddd-dddd-dddd-dddd-dddddddddddd"
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for name in ("assets", "workspaces", "registry"):
                (base / name).mkdir()
            (base / "registry").chmod(0o700)
            route = dict(team=team, project=PROJECT, repository=REPO, base="develop",
                         root=str(base / "workspaces"), staging=str(base / "outgoing.git"),
                         editable_roots=[], issue_scopes={}, source_owner_id=OWNER,
                         source_paths=["docs/generic.md"], source_roots=[],
                         source_registry_root=str(base / "registry"), reviewer_profile="",
                         source_explicit_repository=False, ordinary_public=True)
            authority = dict(owner_id=OWNER, issue_id=UID, team_id=team, project_id=PROJECT,
                             repository=REPO, public=True, ordinary_source=True,
                             description_sha256="a" * 64, paths=["docs/generic.md"])
            policy = base / "native-launcher-routes.json"
            policy.write_text(json.dumps(dict(asset_root=str(base / "assets"), routes={"new-project": route})))
            policy.chmod(0o600)
            env = dict(ITERVOX_ROUTE_KEY="new-project", ITERVOX_ROUTE_ISSUE_ID=UID,
                       ITERVOX_ROUTE_TEAM_ID=team, ITERVOX_ROUTE_PROJECT_ID=PROJECT,
                       ITERVOX_ROUTE_REPOSITORY=REPO, ITERVOX_ROUTE_BASE="develop",
                       ITERVOX_ROUTE_ROOT=route["root"], ITERVOX_ROUTE_STAGING=route["staging"],
                       ITERVOX_ROUTE_SOURCE_AUTHORITY=json.dumps(authority))
            old_here = M["HERE"]
            try:
                M["enrolled_route"].__globals__["HERE"] = base
                with patch.dict(os.environ, env, clear=True):
                    self.assertEqual(M["enrolled_route"]()["team"], team)
                # The enrolled base is an exact protected route value, not a
                # UIF/develop default. Unsafe ref syntax remains closed.
                route["base"] = "release/v1"
                env["ITERVOX_ROUTE_BASE"] = route["base"]
                policy.write_text(json.dumps(dict(asset_root=str(base / "assets"), routes={"new-project": route})))
                with patch.dict(os.environ, env, clear=True):
                    self.assertEqual(M["enrolled_route"]()["base"], "release/v1")
                route["base"] = "release//v1"
                env["ITERVOX_ROUTE_BASE"] = route["base"]
                policy.write_text(json.dumps(dict(asset_root=str(base / "assets"), routes={"new-project": route})))
                with patch.dict(os.environ, env, clear=True), self.assertRaises(SystemExit):
                    M["enrolled_route"]()
            finally:
                M["enrolled_route"].__globals__["HERE"] = old_here

    def test_dynamic_exact_issue_scope_binds_one_native_authority_without_widening(self):
        """A generic unfamiliar project may opt into one paired issue scope."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            registry = base / "registry"
            registry.mkdir(mode=0o700)
            route = dict(team=TEAM, project=PROJECT, repository=REPO, base="develop",
                         root=str(base / "workspaces"), staging=str(base / "outgoing.git"),
                         source_owner_id=OWNER, source_paths=["docs/generic.md"], source_roots=[],
                         source_registry_root=str(registry), editable_roots=[],
                         issue_scopes={UID: ["docs/generic.md"]}, reviewer_profile="reviewer",
                         source_explicit_repository=True, ordinary_public=True, route_key="new-project")
            authority = dict(owner_id=OWNER, issue_id=UID, team_id=TEAM, project_id=PROJECT,
                             repository=REPO, public=True, ordinary_source=True,
                             description_sha256="a" * 64, paths=["docs/generic.md"])
            native_route = dict(key="new-project", team_id=TEAM, project_id=PROJECT,
                                clone_url=REPO, base_branch="develop", root=route["root"],
                                staging_url=route["staging"], source_owner_id=OWNER,
                                source_paths=["docs/generic.md"], source_roots=[],
                                source_explicit_repository=True, reviewer_profile="reviewer",
                                private_stage=True, public_source=True, issue_ids=[UID])
            record = dict(issue_id=UID, identifier=IDENTIFIER,
                          branch_name="feature/nova-47-delivery", route=native_route,
                          source_authority=authority)
            path = registry / ("route-" + hashlib.sha256(UID.encode()).hexdigest() + ".json")

            def write(value):
                path.write_text(json.dumps(value))
                path.chmod(0o600)

            write(record)
            env = dict(ITERVOX_ROUTE_KEY="new-project", ITERVOX_ROUTE_BRANCH=record["branch_name"],
                       ITERVOX_ROUTE_SOURCE_AUTHORITY=json.dumps(authority))
            with patch.dict(os.environ, env, clear=True), patch.object(Path, "cwd", return_value=base / IDENTIFIER):
                self.assertEqual(M["owner_bound_paths"](route, UID), authority)
                self.assertEqual(M["verify_owner_original"](route, authority), record)

                wrong_issue = dict(route, issue_scopes={OTHER_UID: ["docs/generic.md"]})
                with self.assertRaises(SystemExit):
                    M["owner_bound_paths"](wrong_issue, UID)
                widened_authority = dict(authority, paths=["docs/generic.md", "docs/other.md"])
                os.environ["ITERVOX_ROUTE_SOURCE_AUTHORITY"] = json.dumps(widened_authority)
                with self.assertRaises(SystemExit):
                    M["owner_bound_paths"](route, UID)
                os.environ["ITERVOX_ROUTE_SOURCE_AUTHORITY"] = json.dumps(authority)
                with self.assertRaises(SystemExit):
                    M["owner_bound_paths"](dict(route, source_roots=["docs"]), UID)

                # Legacy empty scope remains legacy-only; a selector cannot be
                # injected into an old immutable binding.
                old_route = dict(route, issue_scopes={})
                with self.assertRaises(SystemExit):
                    M["verify_owner_original"](old_route, authority)
                write(dict(record, route=dict(native_route, issue_ids=[])))
                with self.assertRaises(SystemExit):
                    M["verify_owner_original"](route, authority)
                write(dict(record, route=dict(native_route, issue_ids=[OTHER_UID])))
                with self.assertRaises(SystemExit):
                    M["verify_owner_original"](route, authority)

            # Exercise the installed-manifest reader too: the paired scope is
            # checked before any model or worktree action can be selected.
            (base / "assets").mkdir()
            (base / "workspaces").mkdir()
            (base / "outgoing.git").mkdir()
            manifest = base / "native-launcher-routes.json"
            manifest.write_text(json.dumps(dict(asset_root=str(base / "assets"),
                                                routes={"new-project": {k: v for k, v in route.items()
                                                                        if k != "route_key"}})))
            manifest.chmod(0o600)
            launch_env = dict(ITERVOX_ROUTE_KEY="new-project", ITERVOX_ROUTE_ISSUE_ID=UID,
                              ITERVOX_ROUTE_TEAM_ID=TEAM, ITERVOX_ROUTE_PROJECT_ID=PROJECT,
                              ITERVOX_ROUTE_REPOSITORY=REPO, ITERVOX_ROUTE_BASE="develop",
                              ITERVOX_ROUTE_ROOT=route["root"], ITERVOX_ROUTE_STAGING=route["staging"],
                              ITERVOX_ROUTE_SOURCE_AUTHORITY=json.dumps(authority))
            old_here = M["enrolled_route"].__globals__["HERE"]
            try:
                M["enrolled_route"].__globals__["HERE"] = base
                write(record)
                with patch.dict(os.environ, launch_env, clear=True), patch.object(Path, "cwd", return_value=base / IDENTIFIER):
                    enrolled = M["enrolled_route"]()
                self.assertEqual(enrolled["editable_files"], ("docs/generic.md",))
            finally:
                M["enrolled_route"].__globals__["HERE"] = old_here


if __name__ == "__main__":
    unittest.main()
