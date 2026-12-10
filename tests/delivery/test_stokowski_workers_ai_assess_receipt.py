"""No-network Workers Assess effect-boundary and observation regressions."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, patch

from uif import stokowski_workers_ai_free_cutoff as cutoff
from uif import stokowski_workers_ai_free_service as service
from uif.quota_handoff import LinearKey


ISSUE = "39ca838c-fbf4-485c-874d-5c7643296cf1"
OPERATION = "b" * 32
ORIGINAL = "c" * 64
MODEL = "@cf/example/model"


def completed(original):
    return {"status": "completed", "original": original, "receipt": "ray-1", "text": "result"}


class ObserveOwnerTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        db = patch.object(service, "DB", str(Path(directory.name) / "originals.sqlite"))
        db.start()
        self.addCleanup(db.stop)
        service.setup()
        with service.open_db() as connection:
            connection.execute("insert into original values (?,?,?,?,?)",
                               (OPERATION, "2026-01-01", ORIGINAL, 1, cutoff.wire(completed(ORIGINAL))))

    def test_observe_can_only_read_exact_saved_original(self):
        frame = {"action": "observe", "operation": OPERATION, "original": ORIGINAL}
        with patch.object(service, "HTTPSConnection") as network, patch.object(service, "token") as credential:
            self.assertEqual(service.observe(frame), completed(ORIGINAL))
            for replacement in ({"operation": "d" * 32}, {"original": "e" * 64}):
                reply = service.observe({**frame, **replacement})
                self.assertEqual(reply["status"], "unconfirmed")
                self.assertNotIn("text", reply)
            network.assert_not_called()
            credential.assert_not_called()
        with service.open_db() as connection:
            self.assertEqual(connection.execute("select count(*) from original").fetchone(), (1,))


class WorkerReceiptTests(IsolatedAsyncioTestCase):
    async def sender_and_call(self, current):
        stage = cutoff.NativeStage(
            ISSUE, "UIF-1", "assess", "assess", 1, 0, "a" * 64, "plan",
            Path("/var/lib/uif-stokowski/native-core-workspaces/uif/UIF-1"))
        route = cutoff.ProviderRoute(
            "workers-free-assess-test", "cloudflare", "workers-ai", MODEL,
            "1" * 64, "2" * 64, "3" * 64, "4" * 64,
            cutoff.WORKSPACE, cutoff.PROJECT, "maldous/uif", frozenset({"assess"}))
        req = cutoff.PoolRequest(
            LinearKey(cutoff.WORKSPACE, cutoff.PROJECT, ISSUE), "maldous/uif", "5" * 64,
            stage.scope_sha256, OPERATION, "ordinary-software", "assess", "new", (route.route_id,))
        obs = cutoff.RouteAvailability(route, req, "available", 1, 2, "6" * 64, True, True, True)
        sender = await cutoff.Bound(route, 980).reserve_sender(stage, cutoff.PoolSelection(route, obs, None))
        self.assertEqual(sender.selected_route, route)
        call = cutoff.ModelCall(
            cutoff.TurnKey(ISSUE, "assess", 1, 0, OPERATION, "workers-ai", MODEL),
            stage, "assess this", None, None, current)
        return sender, call

    async def test_post_completion_custody_loss_is_not_a_no_start(self):
        sender, call = await self.sender_and_call(AsyncMock(side_effect=(None, cutoff.Unavailable())))
        with patch.object(cutoff, "call_owner", side_effect=lambda uid, frame, timeout: completed(cutoff.digest(frame))):
            with self.assertRaises(cutoff.UnconfirmedTurn):
                await sender.invoke(call)

    async def test_authenticated_correlated_decline_is_a_no_start(self):
        sender, call = await self.sender_and_call(AsyncMock())
        def decline(uid, frame, timeout):
            return {"status": "declined_before_entry", "original": cutoff.digest(frame)}
        with patch.object(cutoff, "call_owner", side_effect=decline):
            with self.assertRaises(cutoff.Unavailable):
                await sender.invoke(call)
        call.assert_current.assert_awaited_once()

    async def test_observer_never_submits_and_only_returns_correlated_completion(self):
        with patch.object(cutoff, "call_owner", return_value=completed(ORIGINAL)) as owner:
            self.assertEqual(await cutoff.observe_original(980, operation=OPERATION, original=ORIGINAL),
                             completed(ORIGINAL))
            owner.assert_called_once_with(980, {"action": "observe", "operation": OPERATION, "original": ORIGINAL}, 5)
            owner.return_value = completed("d" * 64)
            self.assertIsNone(await cutoff.observe_original(980, operation=OPERATION, original=ORIGINAL))
