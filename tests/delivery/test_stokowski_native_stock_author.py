from contextlib import asynccontextmanager
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from uif.handoff_store import digest
from uif.native_model_adapter import TurnKey, Unavailable, UnconfirmedTurn
from uif.provider_discovery import Adapter, NormalProviderDiscovery
from uif.provider_pool import PoolRequest, PoolSelection, ProviderRoute, RouteAvailability
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare.stock_codex import StockCodexBinding, StockCodexRoute, _StockRPC
from uif.stokowski_native_author_receipt import AuthorCaptureAuthority, encode_native_author_receipt
from uif.stokowski_native_provider_runner import ModelCall, NativeStage
from uif.stokowski_native_stock_author import (
    StockNativeAuthorPort, bind_stock_native_author, reserve_stock_native_author,
    retained_stock_author_proof,
)
from uif import stokowski_foo_writer_site as site
from uif.stokowski_mixed_routing import MixedRoutingRelease
from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner
from uif.stokowski_stock_author_grant import StockAuthorGrant
from uif.stokowski_stock_thread_tools import StockThreadToolPolicy


class StockNativeAuthorTests(IsolatedAsyncioTestCase):
    thread = "11111111-1111-4111-8111-111111111111"
    model = "gpt-6.2-sol"
    workspace_id = "00000000-0000-4000-8000-000000000001"
    project_id = "00000000-0000-4000-8000-000000000002"
    issue_id = "00000000-0000-4000-8000-000000000003"

    async def setup_fixture(self):
        self.root = Path(self.enterContext(TemporaryDirectory())) / "UIF-1"
        self.root.mkdir()
        self.env = {"PATH": "/usr/bin:/bin", "HOME": str(self.root),
                    "GIT_AUTHOR_NAME": "Fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
                    "GIT_COMMITTER_NAME": "Fixture", "GIT_COMMITTER_EMAIL": "fixture@example.invalid"}
        self.git("init", "-q", "--initial-branch=fixture")
        (self.root / "proof.md").write_text("baseline\n")
        self.git("add", "proof.md")
        self.git("commit", "-qm", "baseline")
        self.base = self.git("rev-parse", "HEAD")
        self.git("remote", "add", "origin", "https://github.com/maldous/uif.git")
        self.git("update-ref", "refs/remotes/origin/develop", self.base)
        self.stage = NativeStage(self.issue_id, "UIF-1", "investigate", "author", 3, 2,
                                 "f" * 64, "auto", self.root)
        self.route = ProviderRoute("stock-author", "codex", "codex", self.model, "a" * 64,
                                   digest("fixture-subscription"), digest("fixture-login"), "d" * 64,
                                   self.workspace_id, self.project_id, "maldous/uif", frozenset({"author"}))
        self.turn = TurnKey(self.stage.issue_id, "investigate", 3, 2, "e" * 32, "codex", self.model)
        self.guard = AsyncMock()
        self.call = ModelCall(self.turn, self.stage, "synthetic", None, None, self.guard)
        req = PoolRequest(LinearKey(self.workspace_id, self.project_id, self.stage.issue_id), "maldous/uif",
                          sha256(self.base.encode()).hexdigest(), self.stage.scope_sha256, self.turn.invocation,
                          "ordinary-software", "author", "new", (self.route.route_id,))
        self.choice = PoolSelection(self.route, RouteAvailability(
            self.route, req, "available", 1, 2, "b" * 64, True, True, True,
        ), None)
        stock = object.__new__(StockCodexBinding)
        stock.route = StockCodexRoute(self.model, "fixture-user", "pro")
        stock.socket_path = "/run/fixture.sock"
        stock._connection_error = ConnectionError
        stock._cooldown_until = None
        stock._busy = False
        stock._dispatch_reservation = None

        @asynccontextmanager
        async def connect(*_args, **_kwargs):
            yield AsyncMock()

        stock._connect = connect
        self.authority = AsyncMock(return_value=AuthorCaptureAuthority(
            self.base, ("proof.md",), self.turn.invocation, True, True,
        ))
        self.tool_policy = StockThreadToolPolicy(frozenset({"hooks", "plugins", "apps", "multi_agent", "multi_agent_v2"}))
        self.port = StockNativeAuthorPort(self.route, stock, lambda: 1234,
                                          lambda: self.route.credential_epoch_sha256,
                                          AsyncMock(return_value=True), self.authority, "codex", 20,
                                          self.root.parent / "profile", self.tool_policy)
        self.user = {"account": {"type": "chatgpt", "planType": "pro"}, "userId": "fixture-user"}
        self.sessions = {"activeSessionId": "fixture-login", "sessions": [{
            "isActive": True, "sessionId": "fixture-login", "userId": "fixture-user",
            "selectedWorkspaceAccountId": "fixture-subscription",
        }]}
        self.quota = {"accountId": "fixture-subscription", "ordinaryUsageAllowed": True,
                      "rateLimitsByLimitId": {"codex": {
                          "limitId": "codex", "spendControlReached": False, "secondary": None,
                          "primary": {"usedPercent": 25, "windowDurationMins": 300,
                                      "resetsAt": int(time.time()) + 600}}}}
        self.rules = {":root": "read", ":workspace_roots": "write", str(self.port.private_home): "deny"}
        self.requirements = None
        self.config = {
            "config": {"mcp_servers": {}, "plugins": {}, "permissions": {"uif-stock-writer": {
                "filesystem": {"glob_scan_max_depth": None, **self.rules},
            }}},
            "origins": {f"permissions.uif-stock-writer.filesystem.{key}": {
                "name": {"type": "user", "profile": None, "file": str(self.port.private_home / "config.toml")},
                "version": "sha256:" + "b" * 64,
            } for key in self.rules},
        }
        self.thread_result = {
            "activePermissionProfile": {"id": "uif-stock-writer", "extends": None},
            "runtimeWorkspaceRoots": [str(self.root)],
            "modelProvider": "openai", "model": self.model, "serviceTier": "default",
            "approvalPolicy": "never", "cwd": str(self.root),
            "thread": {"id": self.thread, "ephemeral": True, "modelProvider": "openai"},
            "sandbox": {"type": "workspaceWrite", "writableRoots": [str(self.root)],
                        "excludeSlashTmp": True, "excludeTmpdirEnvVar": True, "networkAccess": False},
        }
        self.enterContext(patch("uif.stokowski_native_stock_author._socket_identity", return_value=1234))
        self.enterContext(patch("uif.stokowski_native_stock_author._binary_matches", return_value=True))

    def git(self, *args):
        return subprocess.check_output(("/usr/bin/git", *args), cwd=self.root, env=self.env, text=True).strip()

    def protocol(self, *, final_user=None, wrong_terminal=False, drift_workspace=False):
        async def request(name, params):
            if name == "initialize":
                return {}
            if name == "accountSession/list":
                self.assertEqual(params, {"refreshWorkspaceMetadata": False})
                return self.sessions
            if name == "config/read":
                self.assertEqual(params["cwd"], str(self.root))
                return self.config
            if name == "configRequirements/read":
                return {"requirements": self.requirements}
            if name == "thread/start":
                self.assertEqual(params["config"]["projects"], {str(self.root): {"trust_level": "untrusted"}})
                self.assertTrue(all(params["config"].get("features." + k) is False
                                    for k in self.tool_policy.disabled_features))
                self.assertNotIn("sandbox", params)
                self.assertEqual(params["permissions"], "uif-stock-writer")
                self.assertEqual(params["runtimeWorkspaceRoots"], [str(self.root)])
                if drift_workspace:
                    (self.root / "proof.md").write_text("unowned prior change\n")
                return self.thread_result
            if name in {"thread/read", "experimentalFeature/list", "hooks/list"}:
                self.assertEqual(params["threadId"], self.thread)
                if name == "thread/read":
                    self.assertIs(params["includeTurns"], False)
                    return {"thread": {"id": self.thread, "cwd": str(self.root), "ephemeral": True}}
                if name == "experimentalFeature/list":
                    return {"data": [{"name": key, "enabled": False} for key in self.tool_policy.disabled_features],
                            "nextCursor": None}
                return {"data": [{"cwd": str(self.root), "hooks": [], "warnings": [], "errors": []}]}
            if name == "turn/start":
                self.assertEqual(params["threadId"], self.thread)
                self.assertNotIn("sandboxPolicy", params)
                self.assertNotIn("permissions", params)
                (self.root / "proof.md").write_text("proved postimage\n")
                return {"turn": {"id": "turn-1"}}
            current_turn = self.request.await_args_list
            if name == "account/read":
                self.assertEqual(params, {"refreshToken": False})
                past_turn = any(row.args[0] == "turn/start" for row in current_turn)
                return final_user if past_turn and final_user else self.user
            self.assertEqual(name, "account/rateLimits/read")
            return self.quota

        self.request = AsyncMock(side_effect=request)
        terminal = {"method": "turn/completed", "params": {"threadId": self.thread, "turn": {
            "id": "another-turn" if wrong_terminal else "turn-1", "status": "completed",
            "error": None, "itemsView": "summary",
            "items": [{"type": "agentMessage", "phase": "final_answer", "text": "Stock output"}],
        }}}
        frames = AsyncMock(side_effect=[terminal, OSError("lost terminal")])
        return (
            patch.object(_StockRPC, "request", self.request), patch.object(_StockRPC, "receive", frames),
        )

    def submitted(self):
        return [item for item in self.request.await_args_list if item.args[0] == "turn/start"]

    def protected_binding(self):
        self.owner = OrdinaryRouteOwner(self.root.parent, self.workspace_id, self.project_id,
                                        "maldous/uif", self.base, (self.route,))
        self.source = {"phase": "prepared", "issue_id": self.stage.issue_id,
                       "scope_sha256": self.stage.scope_sha256, "run": self.stage.run,
                       "selection": {"repo": "maldous/uif", "ref": "refs/heads/develop",
                                     "commit": self.base}}
        self.port = bind_stock_native_author(
            self.owner, SimpleNamespace(_read_working_source=lambda _: self.source),
            route=self.route, stock=self.port.stock, owner_pid=self.port.owner_pid,
            credential_epoch=self.port.credential_epoch, assert_isolated=self.port.assert_isolated,
            capture_authority=self.authority, limit_id=self.port.limit_id,
            max_turn_seconds=self.port.max_turn_seconds, private_home=self.port.private_home, thread_tool_policy=self.tool_policy,
        )

    async def test_foo_site_binds_grant_reader_and_exact_thread_to_one_sender(self):
        await self.setup_fixture()
        self.protected_binding()
        info = self.root.stat()
        authority = replace(self.authority.return_value, workspace_directory=(info.st_dev, info.st_ino))
        reader = AsyncMock(return_value=StockAuthorGrant(self.stage, self.turn, self.route, authority))
        release = "uif1359-private-fixture"
        self.port.stock.socket_path = f"/run/{release}/app.sock"
        adapter = Adapter(self.route, AsyncMock(), lambda *_: None)
        discovery = NormalProviderDiscovery((adapter,), clock=lambda: 1, interval=30, timeout=5)
        checked = []

        async def verify(prepared, pid, *, thread_tools=None):
            self.assertEqual(pid, 1234)
            self.assertEqual(prepared.directory, authority.workspace_directory)
            self.assertEqual(tuple(f.path for f in prepared.preimage), authority.approved_paths)
            if thread_tools is not None:
                self.assertEqual(thread_tools.thread_id, self.thread)
                self.assertEqual(thread_tools.workspace, str(self.root))
                checked.append(thread_tools)
            return True

        def fixture_isolation(release, *, owner_pid, verify_enrolled_policy):
            return verify_enrolled_policy

        with patch.object(site, "_NATIVE_ROOT", self.root.parent), patch.object(
            site, "bind_stock_writer_isolation", side_effect=fixture_isolation,
        ), patch.object(site, "_private_socket_identity", return_value=(1, 2)):
            finalize = site.prepare_foo_writer_release(
                MixedRoutingRelease(discovery, self.owner), release=release, route=self.route,
                stock=self.port.stock, owner_pid=self.port.owner_pid, credential_epoch=self.port.credential_epoch,
                read_author_grant=reader, verify_enrolled_policy=verify, thread_tool_policy=self.tool_policy,
                limit_id="codex", max_turn_seconds=20,
            )
            self.port = finalize(SimpleNamespace(_read_working_source=lambda _: self.source)).stock_author
            self.rules = {":root": "read", ":workspace_roots": "write", str(self.port.private_home): "deny"}
            self.config["config"]["permissions"]["uif-stock-writer"]["filesystem"] = {
                "glob_scan_max_depth": None, **self.rules,
            }
            self.config["origins"] = {f"permissions.uif-stock-writer.filesystem.{k}": {
                "name": {"type": "user", "profile": None, "file": str(self.port.private_home / "config.toml")},
                "version": "sha256:" + "b" * 64,
            } for k in self.rules}
            reader.assert_not_awaited()
            sender = await reserve_stock_native_author(self.stage, self.choice, self.port)
            request, frames = self.protocol()
            with request, frames:
                result = await sender.invoke(self.call)
        self.assertEqual(reader.await_count, 2)
        for call in reader.await_args_list:
            self.assertEqual(call.args, (self.stage, self.turn))
        self.assertEqual(len(checked), 2)
        self.assertEqual(checked[0], checked[1])
        self.assertEqual(result.author_receipt.operation, self.turn.invocation)
        self.assertEqual(len(self.submitted()), 1)

    async def test_exact_thread_observation_reaches_existing_verifier(self):
        await self.setup_fixture()
        self.protected_binding()
        for lose_after_send in (False, True):
            request, frames = self.protocol()
            observed = []

            async def verify(prepared, pid, *, thread_tools=None):
                if thread_tools is None:
                    return True
                observed.append(thread_tools)
                self.assertEqual(pid, self.port.owner_pid())
                self.assertEqual((thread_tools.thread_id, thread_tools.workspace),
                                 (self.thread, str(prepared.workspace)))
                self.assertEqual(thread_tools.disabled_features, self.tool_policy.disabled_features)
                return lose_after_send and not self.submitted()

            self.port.assert_isolated.side_effect = verify
            sender = await reserve_stock_native_author(self.stage, self.choice, self.port)
            with self.subTest(lose_after_send=lose_after_send), request, frames:
                with self.assertRaises(UnconfirmedTurn if lose_after_send else Unavailable):
                    await sender.invoke(self.call)
                self.assertEqual(len(self.submitted()), int(lose_after_send))
                self.assertEqual(len(observed), 1 + int(lose_after_send))

    async def test_conflicting_managed_requirements_refuse_before_thread_creation(self):
        for requirements in (
            {"featureRequirements": {"hooks": True}},
            {"featureRequirements": {"plugins": True}},
            {"hooks": {"SessionStart": [{"fixture": True}]}},
        ):
            await self.setup_fixture()
            self.requirements = requirements
            request, frames = self.protocol()
            sender = await reserve_stock_native_author(self.stage, self.choice, self.port)
            with self.subTest(requirements=requirements), request, frames, self.assertRaises(Unavailable):
                await sender.invoke(self.call)
            self.assertFalse(any(x.args[0] in ("thread/start", "turn/start") for x in self.request.await_args_list))

    async def test_connector_configuration_refuses_before_creating_thread(self):
        for key in ("mcp_servers", "plugins"):
            await self.setup_fixture()
            self.config["config"][key] = {"fixture": {}}
            request, frames = self.protocol()
            sender = await reserve_stock_native_author(self.stage, self.choice, self.port)
            with self.subTest(key=key), request, frames, self.assertRaises(Unavailable):
                await sender.invoke(self.call)
            self.assertFalse(any(x.args[0] in ("thread/start", "turn/start") for x in self.request.await_args_list))

    async def test_protected_stock_writer_checks_core_source_before_submission(self):
        await self.setup_fixture()
        self.protected_binding()
        sender = await reserve_stock_native_author(self.stage, self.choice, self.port)
        request, frames = self.protocol()
        with request, frames:
            self.source["selection"]["commit"] = "1" * 40
            with self.assertRaisesRegex(Unavailable, "differs from Core"):
                await sender.invoke(self.call)
            self.request.assert_not_awaited()
            self.source["selection"]["commit"] = self.base
            result = await sender.invoke(self.call)
        self.assertEqual(len(self.submitted()), 1)
        self.assertEqual(result.author_receipt.base_commit, self.base)
        self.assertEqual(result.author_receipt.changed[0].path, "proof.md")

    async def test_exact_stock_turn_proves_candidate_with_no_other_paths(self):
        await self.setup_fixture()
        self.thread_result["sandbox"]["writableRoots"] = []
        writer = lambda pid: {"service": "enrolled-stock.service", "uid": 1000,
                              "pid": pid, "invocation": "a"*32}
        self.port = replace(self.port, observe_writer_incarnation=writer)
        sender = await reserve_stock_native_author(self.stage, self.choice, self.port)
        request, frames = self.protocol()
        with request, frames:
            result = await sender.invoke(self.call)
        self.assertEqual(len(self.submitted()), 1)
        self.assertEqual(result.stock_author_proof.thread_id, self.thread)
        self.assertEqual(result.stock_author_proof.turn_id, "turn-1")
        self.assertEqual(result.stock_author_proof.writer_incarnation, writer(self.port.owner_pid()))
        self.assertEqual(result.author_receipt.changed[0].path, "proof.md")

        self.git("commit", "-qam", "candidate")
        self.git("branch", "-m", "stokowski/uif-1/fixture")
        candidate = self.git("rev-parse", "HEAD")
        stage = replace(self.stage, stage="independent-review", role="review", attempt=0, permission_mode="plan")
        binding = {"issue": stage.issue_identifier, "issue_id": stage.issue_id, "run": stage.run,
                   "state": stage.stage, "scope_sha256": stage.scope_sha256, "kind": "git",
                   "repo": self.route.repository, "base": "develop", "candidate": candidate,
                   "branch": "stokowski/uif-1/fixture", "integration_baseline": self.base,
                   "invocation": "7" * 32, "human_context_sha256": "a" * 64}
        record = {"attempt": 2, "session_id": result.session_id, "result_text": result.text,
                  "provider_receipt": {"invocation": self.turn.invocation,
                  "stock_author_proof": asdict(result.stock_author_proof),
                  "author_workspace_receipt": encode_native_author_receipt(result.author_receipt).decode()}}
        self.assertTrue(retained_stock_author_proof(record, self.route, stage, binding))
        from copy import deepcopy
        historical = deepcopy(record)
        historical["provider_receipt"]["stock_author_proof"].pop("writer_incarnation")
        self.assertTrue(retained_stock_author_proof(historical, self.route, stage, binding))
        altered = deepcopy(record)
        altered["provider_receipt"]["stock_author_proof"]["writer_incarnation"]["invocation"] = "bad"
        self.assertFalse(retained_stock_author_proof(altered, self.route, stage, binding))
        self.assertFalse(retained_stock_author_proof({**record, "result_text": "unrelated"},
                                                    self.route, stage, binding))
        self.assertFalse(retained_stock_author_proof(record, self.route, stage,
                                                    {**binding, "candidate": self.base}))
        (self.root / "extra.md").write_text("unapproved\n")
        self.git("add", "extra.md")
        self.git("commit", "-qm", "extra path")
        self.assertFalse(retained_stock_author_proof(
            record, self.route, stage, {**binding, "candidate": self.git("rev-parse", "HEAD")},
        ))
        record["provider_receipt"].pop("stock_author_proof")
        self.assertFalse(retained_stock_author_proof(record, self.route, stage, binding))

    async def test_writer_incarnation_change_after_send_is_an_uncertain_original(self):
        await self.setup_fixture()
        observed = []
        def observe(pid):
            observed.append(pid)
            return {"service": "enrolled-stock.service", "uid": 1000, "pid": pid,
                    "invocation": ("a" if len(observed) == 1 else "b")*32}
        port = replace(self.port, observe_writer_incarnation=observe)
        sender = await reserve_stock_native_author(self.stage, self.choice, port)
        protocol, frames = self.protocol()
        with protocol, frames, self.assertRaises(UnconfirmedTurn):
            await sender.invoke(self.call)
        self.assertEqual(len(self.submitted()), 1)

    async def test_refuses_wrong_implicit_root_or_additional_writable_roots(self):
        await self.setup_fixture()
        sender = await reserve_stock_native_author(self.stage, self.choice, self.port)
        for cwd, roots in ((str(self.root.parent), []), (str(self.root), [str(self.root.parent)]),
                           (str(self.root), None)):
            with self.subTest(cwd=cwd, roots=roots):
                self.thread_result["cwd"] = cwd
                self.thread_result["sandbox"]["writableRoots"] = roots
                request, frames = self.protocol()
                with request, frames, self.assertRaisesRegex(Unavailable, "refused before turn"):
                    await sender.invoke(self.call)
                self.assertFalse(self.submitted())

    async def test_wrong_profile_root_or_untrusted_rule_source_refuses_before_send(self):
        for fault in ("wrong-profile", "extra-root", "inherited", "missing-deny", "project-origin"):
            with self.subTest(fault=fault):
                await self.setup_fixture()
                name = "uif-stock-writer"
                profile = self.config["config"]["permissions"][name]
                if fault == "wrong-profile":
                    self.thread_result["activePermissionProfile"]["id"] = ":workspace"
                elif fault == "extra-root":
                    self.thread_result["runtimeWorkspaceRoots"].append(str(self.root.parent))
                elif fault == "inherited":
                    profile["extends"] = ":workspace"
                elif fault == "missing-deny":
                    del profile["filesystem"][str(self.port.private_home)]
                else:
                    self.config["origins"][f"permissions.{name}.filesystem.:root"]["name"]["type"] = "project"
                sender = await reserve_stock_native_author(self.stage, self.choice, self.port)
                request, frames = self.protocol()
                with request, frames, self.assertRaises(Unavailable):
                    await sender.invoke(self.call)
                self.assertFalse(self.submitted())

    async def test_policy_and_login_still_current_after_final_capture(self):
        for fault in ("isolation", "same-account-login"):
            with self.subTest(fault=fault):
                await self.setup_fixture()
                authority = self.authority.return_value
                captures = 0

                async def capture(call):
                    nonlocal captures
                    captures += 1
                    if captures == 2:
                        if fault == "isolation":
                            self.port.assert_isolated.return_value = False
                        else:
                            self.sessions["activeSessionId"] = "other-login"
                            self.sessions["sessions"][0]["sessionId"] = "other-login"
                    return authority

                self.authority.side_effect = capture
                sender = await reserve_stock_native_author(self.stage, self.choice, self.port)
                request, frames = self.protocol()
                with request, frames, self.assertRaises(Unavailable):
                    await sender.invoke(self.call)
                self.assertEqual(captures, 2)
                self.assertFalse(self.submitted())

    async def test_private_login_or_policy_drift_uses_original_send_boundary(self):
        for fault in ("legacy-user", "workspace", "ambiguous", "edition-before", "edition-after", "login-after"):
            with self.subTest(fault=fault):
                await self.setup_fixture()
                if fault == "legacy-user":
                    self.sessions["activeSessionId"] = self.user["userId"]
                elif fault == "workspace":
                    self.sessions["sessions"][0]["selectedWorkspaceAccountId"] = "different-workspace"
                elif fault == "ambiguous":
                    self.sessions["sessions"] *= 2
                sender = await reserve_stock_native_author(self.stage, self.choice, self.port)
                request, frames = self.protocol()
                original = self.request.side_effect

                async def drift(name, params):
                    if name == "config/read":
                        count = sum(row.args[0] == name for row in self.request.await_args_list)
                        if (fault, count) in (("edition-before", 2), ("edition-after", 3)):
                            for origin in self.config["origins"].values():
                                origin["version"] = "sha256:" + "9" * 64
                    if fault == "login-after" and name == "accountSession/list" and self.submitted():
                        self.sessions["activeSessionId"] = "new-login"
                        self.sessions["sessions"][0]["sessionId"] = "new-login"
                    return await original(name, params)

                self.request.side_effect = drift
                after_send = fault in ("login-after", "edition-after")
                with request, frames, self.assertRaises(UnconfirmedTurn if after_send else Unavailable):
                    await sender.invoke(self.call)
                self.assertEqual(len(self.submitted()), int(after_send))

    async def test_wrong_sandbox_or_initial_account_refuses_before_submit(self):
        await self.setup_fixture()
        unqualified = replace(self.port, assert_isolated=AsyncMock(return_value=False))
        unwritable = await reserve_stock_native_author(self.stage, self.choice, unqualified)
        request, frames = self.protocol()
        with request, frames, self.assertRaises(Unavailable):
            await unwritable.invoke(self.call)
        self.request.assert_not_awaited()
        sender = await reserve_stock_native_author(self.stage, self.choice, self.port)
        self.thread_result["sandbox"]["writableRoots"].append("/tmp")
        request, frames = self.protocol()
        with request, frames, self.assertRaises(Unavailable):
            await sender.invoke(self.call)
        self.assertEqual(self.submitted(), [])
        self.thread_result["sandbox"]["writableRoots"].pop()
        request, frames = self.protocol(drift_workspace=True)
        with request, frames, self.assertRaises(Unavailable):
            await sender.invoke(self.call)
        self.assertEqual(self.submitted(), [])
        (self.root / "proof.md").write_text("baseline\n")
        self.quota["accountId"] = "different-subscription"
        request, frames = self.protocol()
        with request, frames, self.assertRaises(Unavailable):
            await sender.invoke(self.call)
        self.assertEqual(self.submitted(), [])

    async def test_changed_account_and_wrong_terminal_preserve_uncertainty_without_retry(self):
        for wrong_terminal in (False, True):
            with self.subTest(wrong_terminal=wrong_terminal):
                await self.setup_fixture()
                sender = await reserve_stock_native_author(self.stage, self.choice, self.port)
                request, frames = self.protocol(
                    wrong_terminal=wrong_terminal, final_user={**self.user, "userId": "different-user"},
                )
                with request, frames, self.assertRaises(UnconfirmedTurn):
                    await sender.invoke(self.call)
                self.assertEqual(len(self.submitted()), 1)
