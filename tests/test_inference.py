from unittest import TestCase
from unittest.mock import Mock

from uif.inference import EnrolledAdapters, confirm_generation, lookup_identity
from uif.worker import _tool_result, _PROBE, ProviderPool, UnexpectedBilling


class InferenceTests(TestCase):
    def test_structured_variants_keep_identity_and_finish_checks(self):
        function = {"name": "record_color", "arguments": {"color": "blue"}}
        call = dict(type="function", function=function)
        for message, finish in [({"function_call": function}, "function_call"),
                                ({"tool_calls": call}, "tool_calls"),
                                ({"tool_calls": [call]}, "tool_calls")]:
            choice = dict(message=message, finish_reason=finish)
            response = dict(model="model", choices=[choice])
            self.assertEqual(_tool_result(response, "model", "probe", _PROBE)[0], {"color": "blue"})
            self.assertIsNone(_tool_result(response, "other", "probe", _PROBE)[0])
            choice["finish_reason"] = "length"
            self.assertIsNone(_tool_result(response, "model", "probe", _PROBE)[0])
        choice.update(finish_reason="tool_calls", message=dict(tool_calls=[dict(call, type="custom")]))
        self.assertIsNone(_tool_result(response, "model", "probe", _PROBE)[0])
        choice.update(finish_reason="function_call", message=dict(tool_calls=[call], function_call=function))
        self.assertIsNone(_tool_result(response, "model", "probe", _PROBE)[0])

    def test_exact_receipt_only(self):
        client = Mock()
        msg = dict(id="gen-12345678", provider="A", model="a/b:free")
        evidence = lookup_identity(msg, msg["model"], "A")
        pending = dict(model=msg["model"], outcome="inference_uncertain", lookup=evidence)
        row = dict(id=msg["id"], model=msg["model"], provider_name="A", is_byok=False,
                   usage=0, total_cost=0, cancelled=False, finish_reason="stop")
        for changed in [dict(id="gen-00000000"), dict(provider_name="B"), dict(model="other"),
                        dict(cancelled=True), dict(finish_reason=None)]:
            client._request.return_value = dict(data=row | changed)
            self.assertFalse(confirm_generation(client, pending))
        client._request.return_value = dict(data=row)
        self.assertTrue(confirm_generation(client, pending))
        client._request.assert_called_with("generation?id=gen-12345678")
        client._request.return_value = dict(data=row, error={})
        self.assertFalse(confirm_generation(client, pending))
        client._request.return_value = dict(data=row | {"total_cost": 1, "provider_name": "other"})
        with self.assertRaises(UnexpectedBilling):
            confirm_generation(client, pending)
        client.report_billing_hold.assert_called_once()
        del client._request.return_value["data"]["usage"]
        with self.assertRaises(UnexpectedBilling):
            confirm_generation(client, pending)
        from uif.worker import _Unavailable
        client._request.side_effect = _Unavailable()
        self.assertFalse(confirm_generation(client, pending))
        self.assertIsNone(lookup_identity(dict(msg, usage={}), msg["model"], "A"))

    def test_all_enrolled_accounts_are_considered_each_stage(self):
        a, b = Mock(account="A"), Mock(account="B")
        adapters = EnrolledAdapters([lambda record: a, lambda record: b])
        pool = ProviderPool(adapters.clients(None), None)
        for index, stage in enumerate(("select", "implement", "correct", "review")):
            a.health.return_value = (True, index % 2)
            b.health.return_value = (True, 1 - index % 2)
            self.assertIs(pool.ask(stage, "", {}, _PROBE), (a, b)[index % 2].ask.return_value)
        self.assertEqual(a.health.call_count, 4)
        self.assertEqual(b.health.call_count, 4)

    def test_fresh_validated_stage_only_wakes_administrative_delays(self):
        from uif import engine, service, worker

        history = worker.RouteHistory()
        adapter = Mock(account="A")
        adapter.ask.side_effect = worker.CapacityError()
        pool = service.DeliveryProviders([adapter], Mock(), None, {"a.md"}, history=history)
        with self.assertRaises(worker.CapacityError) as error:
            pool.ask("review", "", {}, _PROBE)
        op = dict(stage="build", error="CapacityError", retry_at=900,
                  recovery_wait=error.exception.recovery_wait)
        lane = Mock(recovery_changed=lambda route, op: history.recovered(op))
        history.observe("one", "probe", "tool_response", 1)
        history.observe("one", "review", "invalid", 1)
        self.assertFalse(engine.retry_ready(lane, op, 60))
        history.observe("one", "review", "tool_response", 1)
        self.assertTrue(engine.retry_ready(lane, op, 60))
        self.assertFalse(engine.retry_ready(lane, dict(op, provider_not_before=120), 60))
        self.assertFalse(engine.retry_ready(lane, dict(op, inference_pending={}), 60))
