"""Generic owner-bound route checks against the native RouteBinding JSON shape."""
import hashlib
import json
import os
import runpy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


M = runpy.run_path(str(Path(__file__).with_name("opencode")))
OWNER = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
UID = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
TEAM = "53f584e7-70a1-4b1e-b982-b815210e47d4"
PROJECT = "cccccccc-cccc-cccc-cccc-cccccccccccc"
REPO = "https://github.com/example/new-project.git"
IDENTIFIER = "NOVA-47"


class GenericOwnerRoute(unittest.TestCase):
    def test_direct_native_route_binding_allows_new_project_and_rejects_non_native_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            registry = base / "registry"
            registry.mkdir(mode=0o700)
            route = dict(team=TEAM, project=PROJECT, repository=REPO, base="develop",
                         root=str(base / "workspaces"), staging=str(base / "outgoing.git"),
                         source_owner_id=OWNER, source_paths=["docs/generic.md"], source_roots=[],
                         source_registry_root=str(registry), editable_roots=[], issue_scopes={},
                         reviewer_profile="", source_explicit_repository=True, route_key="new-project")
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
                         source_explicit_repository=False)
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
            finally:
                M["enrolled_route"].__globals__["HERE"] = old_here


if __name__ == "__main__":
    unittest.main()
