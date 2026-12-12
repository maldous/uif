from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from uif.stokowski_normal_delivery_runtime import bind_normal_delivery_runtime
from uif.stokowski_writable_native_admission import WritableNativeAuthorAdmission


class NormalDeliveryRuntimeRecoveryTests(IsolatedAsyncioTestCase):
    async def test_restart_and_review_use_retained_admission_not_fresh_head(self):
        admission = object.__new__(WritableNativeAuthorAdmission)
        retained = Mock(return_value=admission)
        proof = object()
        control = Mock(return_value=proof)
        compose = NS(remote=object(), install_normal_delivery_reader=Mock(),
                     restore_normal_delivery=Mock())
        fresh = Mock(side_effect=AssertionError("recovery consulted the mutable fresh head"))
        runtime = bind_normal_delivery_runtime(composition=compose, installation_sha256="a"*64,
            control_identity=object(), read_approved_plan=Mock(), review_owner_ready=Mock(),
            publisher_owner_ready=Mock(), read_control=control, read_admission=fresh,
            scope_for=lambda _: "b"*64, read_retained_admission=retained)
        owner, issue = NS(project_name="UIF"), NS(id="00000000-0000-4000-8000-000000000042")
        resume = AsyncMock(return_value=True)
        with patch("uif.stokowski_normal_delivery_runtime.verify_normal_delivery_continuation") as verify:
            self.assertIs(runtime.restore(owner, issue, "b"*64), proof)
            self.assertTrue(await runtime.continue_dispatch(
                owner, issue, NS(state_name="independent-review"), None, resume))
            self.assertEqual(verify.call_count, 2)
            for check in verify.call_args_list:
                self.assertIs(check.kwargs["admission"], admission)
                self.assertTrue(check.kwargs["allow_stage_progression"])
        self.assertEqual(retained.call_count, 2)
        self.assertTrue(all(call.kwargs["action"] == "read" for call in control.call_args_list))
        fresh.assert_not_called()
        compose.restore_normal_delivery.assert_called_once_with(owner, issue, proof)

    async def test_author_checkpoint_precedes_control_advance(self):
        admission = object.__new__(WritableNativeAuthorAdmission)
        owner, issue = NS(project_name="UIF"), NS(id="00000000-0000-4000-8000-000000000043")
        attempt = NS(state_name="investigate")
        proof = object()
        calls = []
        async def prepare(*args):
            self.assertEqual(args, (owner, issue, attempt, admission))
            calls.append("prepare")
        def read(_, *, action):
            self.assertEqual(action, "advance")
            self.assertEqual(calls, ["prepare"])
            calls.append("advance")
            return proof
        runtime = bind_normal_delivery_runtime(
            composition=NS(remote=object(), install_normal_delivery_reader=Mock()),
            installation_sha256="a"*64, control_identity=object(), read_approved_plan=Mock(),
            review_owner_ready=Mock(), publisher_owner_ready=Mock(), read_control=read,
            read_admission=Mock(return_value=admission), scope_for=lambda _: "b"*64,
            prepare_author_candidate=prepare)
        resume = AsyncMock(return_value=True)
        with patch("uif.stokowski_normal_delivery_runtime.verify_normal_delivery_continuation"):
            self.assertTrue(await runtime.continue_dispatch(owner, issue, attempt, None, resume))
        self.assertEqual(calls, ["prepare", "advance"])
        resume.assert_awaited_once_with(owner, issue, attempt, proof)
