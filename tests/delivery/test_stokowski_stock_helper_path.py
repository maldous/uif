"""Normal Stock sender boundary: local provider fixture, no external calls."""
from dataclasses import replace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from uif import stokowski_foo_stock_author_site as site
from uif.provider_discovery import Adapter

import test_stokowski_native_stock_author as fixture
from uif.stokowski_native_stock_author import reserve_stock_native_author
from uif.native_model_adapter import Unavailable


class StockHelperPathTests(IsolatedAsyncioTestCase):
    async def invoke(self, helper_path):
        owner = fixture.StockNativeAuthorTests()
        await owner.setup_fixture()
        for function, args, kwargs in owner._cleanups:
            self.addCleanup(function, *args, **kwargs)
        owner._cleanups.clear()
        owner.port = replace(owner.port, helper_search_path=helper_path)
        sender = await reserve_stock_native_author(owner.stage, owner.choice, owner.port)
        request, frames = owner.protocol()
        with request, frames:
            try:
                result = await sender.invoke(owner.call)
            except Unavailable as error:
                result = error
        return owner, result

    async def test_qualified_foo_path_reaches_first_turn_with_named_confinement(self):
        owner, result = await self.invoke("/usr/bin:/bin")
        starts = [row.args[1] for row in owner.request.await_args_list if row.args[0] == "thread/start"]
        self.assertEqual(len(starts), 1)
        start = starts[0]
        self.assertEqual(start["config"]["shell_environment_policy.inherit"], "none")
        self.assertEqual(start["config"]["shell_environment_policy.set"], {"PATH": "/usr/bin:/bin"})
        self.assertEqual(start["permissions"], "uif-stock-writer")
        self.assertEqual(start["runtimeWorkspaceRoots"], [str(owner.root)])
        self.assertNotIn("sandboxPolicy", start)
        self.assertEqual(len(owner.submitted()), 1)
        self.assertEqual(result.text, "Stock output")
        self.assertEqual(result.stock_author_proof.thread_id, owner.thread)
        self.assertEqual(result.author_receipt.operation, owner.turn.invocation)

    async def test_unselected_stock_defaults_have_no_environment_override(self):
        owner, result = await self.invoke(None)
        start = next(row.args[1] for row in owner.request.await_args_list if row.args[0] == "thread/start")
        self.assertNotIn("shell_environment_policy.inherit", start["config"])
        self.assertNotIn("shell_environment_policy.set", start["config"])
        self.assertEqual(len(owner.submitted()), 1)
        self.assertEqual(result.text, "Stock output")

    async def test_arbitrary_helper_path_refused_before_thread_or_turn(self):
        owner, result = await self.invoke("/tmp")
        self.assertIsInstance(result, Unavailable)
        self.assertFalse(any(row.args[0] in {"thread/start", "turn/start"} for row in owner.request.await_args_list))

    async def test_foo_owner_opt_in_is_forwarded_without_changing_legacy_sender(self):
        owner, _ = await self.invoke(None)
        sender = site.FooStockAuthorSender(
            "fixture-release", owner.route, owner.port.stock, owner.port.owner_pid,
            owner.port.credential_epoch, owner.port.assert_isolated, "codex", 20,
            Adapter(owner.route, owner.guard, lambda *_: None), owner.authority, owner.tool_policy,
        )
        for value in (None, "/usr/bin:/bin"):
            with self.subTest(helper_path=value), patch.object(site, "prepare_foo_writer_release") as prepare:
                finalize, _ = site.stock_author_release_ports(replace(sender, helper_search_path=value))
                finalize(object(), object())
                self.assertEqual(prepare.call_args.kwargs["helper_search_path"], value)
        self.assertIsNone(sender.helper_search_path)
