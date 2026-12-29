"""Deterministic provider, confidentiality and continuity fixtures."""

import json
import threading
import unittest
from contextlib import contextmanager
from dataclasses import replace
from unittest.mock import Mock, patch

from uif.ops_chat import Admission, Answer, Chat, Rejected, Route, openrouter_free_route
from uif.worker import OpenRouter, _Unavailable

GOOD = Admission("available", True, 65_536, frozenset({"text", "max_tokens"}))
EVIDENCE = {
    "sources": [
        {
            "reference": "provider_capacity",
            "visibility": "public",
            "text": "Free quota status: 3",
        },
        {
            "reference": "operation_state",
            "visibility": "private",
            "text": "Private fixture value",
        },
    ]
}
REPLY = Answer("The Free quota has three requests.", ("provider_capacity",), cost=0)


def route(
    key="primary",
    *,
    account=None,
    complete=None,
    verify=None,
    approve=None,
    private=False,
):
    return Route(
        key,
        "Fixture " + key,
        "fixture-model",
        account or key,
        frozenset({"test-scope"}),
        approve if approve is not None else Mock(return_value=True),
        verify if verify is not None else Mock(return_value=GOOD),
        complete if complete is not None else Mock(return_value=REPLY),
        private,
    )


class ChatTests(unittest.TestCase):
    def setUp(self):
        self.now = 100

    def ask(
        self,
        chat,
        question="What is the Free quota?",
        session=None,
        *,
        evidence=EVIDENCE,
        **kwargs,
    ):
        return chat.ask("operator", "test-scope", question, evidence, session, **kwargs)

    def test_unavailable_fallback_and_scope(self):
        chat = Chat(clock=lambda: self.now, session_ttl=10)
        result = self.ask(chat)
        self.assertEqual(result["state"], "unavailable")
        self.assertEqual(result["references"][0], "provider_capacity")
        self.assertIsNone(result["provider"])
        self.assertNotIn("Private fixture value", repr(result))
        token = result["session"]
        for actor, project in (("another", "test-scope"), ("operator", "other-scope")):
            with self.assertRaises(LookupError):
                chat.ask(actor, project, "What?", EVIDENCE, token)
        self.now += 10
        with self.assertRaises(LookupError):
            self.ask(chat, session=token)

    def test_fallback_returns_only_matching_evidence(self):
        chat = Chat()
        self.assertEqual(self.ask(chat)["references"], ["provider_capacity"])
        self.assertEqual(self.ask(chat, "Moon circumference?")["references"], [])

    def test_sticky_provider_exhaustion_explicit_change_and_summary(self):
        available = Mock(side_effect=[GOOD, Admission("exhausted")])
        primary = route(verify=available)
        secondary = route("secondary")
        chat = Chat((primary, secondary), clock=lambda: self.now)
        first = self.ask(chat)
        self.assertEqual(first["state"], "answered")
        token = first["session"]
        exhausted = self.ask(chat, "Any capacity left?", token)
        self.assertEqual(exhausted["state"], "exhausted")
        self.assertEqual(exhausted["route"], "primary")
        secondary.complete.assert_not_called()
        changed = self.ask(chat, "Any capacity left?", token, route="secondary")
        self.assertEqual(changed["state"], "answered")
        self.assertTrue(changed["provider_changed"])
        self.assertEqual(changed["previous_provider"], "Fixture primary")
        prompt = secondary.complete.call_args.args[0]
        self.assertEqual(prompt.summary[0].answer, REPLY.answer)
        self.assertEqual(
            [item.reference for item in prompt.sources], ["provider_capacity"]
        )

    def test_unavailable_first_route_can_choose_initial_eligible_provider(self):
        nonzero = route(
            verify=Mock(return_value=Admission("available", False, 100_000))
        )
        backup = route("secondary")
        result = self.ask(Chat((nonzero, backup)))
        self.assertEqual(result["route"], "secondary")
        nonzero.complete.assert_not_called()
        backup.complete.assert_called_once()

    def test_unknown_inference_prevents_same_prompt_even_in_new_session(self):
        primary = route(complete=Mock(side_effect=OSError("private response detail")))
        backup = route("secondary")
        chat = Chat((primary, backup), clock=lambda: self.now, cooldown=30)
        first = self.ask(chat)
        self.assertEqual(first["state"], "uncertain")
        self.assertNotIn("private response detail", repr(first))
        self.now += 31
        replay = self.ask(chat, session=first["session"], route="secondary")
        self.assertEqual(replay["state"], "uncertain")
        unbound = self.ask(chat, route="secondary")
        self.assertEqual(unbound["state"], "uncertain")
        backup.complete.assert_not_called()
        primary.complete.assert_called_once()
        fresh = self.ask(chat, "What changed?", first["session"], route="secondary")
        self.assertEqual(fresh["state"], "answered")

    def test_cooldown_does_not_taint_an_unsent_question(self):
        primary = route(complete=Mock(side_effect=[TimeoutError("lost"), REPLY]))
        chat = Chat((primary,), clock=lambda: self.now, cooldown=30)
        first = self.ask(chat)
        second = self.ask(chat, "Another question", first["session"])
        self.assertEqual(second["state"], "unknown")
        self.now += 31
        recovered = self.ask(chat, "Another question", first["session"])
        self.assertEqual(recovered["state"], "answered")
        self.assertEqual(primary.complete.call_count, 2)

    def test_rolling_budget_and_throttle_are_distinct(self):
        candidate = route(
            complete=Mock(side_effect=[Rejected("throttled"), REPLY, REPLY])
        )
        chat = Chat(
            (candidate,), clock=lambda: self.now, cooldown=30, requests_per_hour=2
        )
        first = self.ask(chat)
        self.assertEqual(first["state"], "throttled")
        self.assertEqual(self.ask(chat, "Next", first["session"])["state"], "throttled")
        self.now += 31
        self.assertEqual(self.ask(chat, "Next", first["session"])["state"], "answered")
        self.assertEqual(self.ask(chat, "Third")["state"], "budget_exhausted")
        self.assertEqual(candidate.verify.call_count, 2)
        self.now += 3_600
        self.assertEqual(self.ask(chat, "Third")["state"], "answered")

    def test_expired_evidence_does_not_enter_cross_provider_summary(self):
        private = route("private", private=True)
        public = route("public")
        chat = Chat((private, public))
        first = self.ask(chat)
        self.assertEqual(first["state"], "answered")
        self.assertIn("Private fixture value", repr(private.complete.call_args.args[0]))
        next_turn = self.ask(
            chat, "Can you continue?", first["session"], route="public"
        )
        self.assertEqual(next_turn["state"], "answered")
        prompt = public.complete.call_args.args[0]
        self.assertEqual(prompt.summary, ())
        self.assertNotIn("Private fixture value", repr(prompt))

    def test_refreshed_source_preserves_question_without_stale_answer(self):
        candidate = route()
        chat = Chat((candidate,))
        first = self.ask(chat)
        updated = {
            "sources": [{**EVIDENCE["sources"][0], "text": "Free quota status: 2"}]
        }
        self.ask(chat, "And now?", first["session"], evidence=updated)
        (previous,) = candidate.complete.call_args.args[0].summary
        self.assertEqual(previous.question, "What is the Free quota?")
        self.assertEqual(previous.answer, "")
        self.assertEqual(previous.references, ("provider_capacity",))

    def test_untrusted_references_are_never_returned(self):
        bad = route(
            complete=Mock(return_value=Answer("Fabricated text.", ("unbound-secret",)))
        )
        result = self.ask(Chat((bad,)))
        self.assertEqual(result["state"], "insufficient_evidence")
        self.assertNotIn("unbound-secret", result["references"])
        self.assertNotIn("Fabricated text.", result["answer"])

    def test_bad_cost_disables_all_routes_on_account(self):
        first = route(
            account="shared",
            complete=Mock(return_value=Answer("value", ("provider_capacity",), 1)),
        )
        same_account = route("different", account="shared")
        chat = Chat((first, same_account))
        result = self.ask(chat)
        self.assertEqual(result["state"], "unexpected_billing")
        next_turn = self.ask(chat, "Next", result["session"], route="different")
        self.assertEqual(next_turn["state"], "disabled")
        same_account.verify.assert_not_called()
        same_account.complete.assert_not_called()

    def test_in_flight_question_is_not_sent_twice(self):
        active = threading.Event()
        release = threading.Event()

        def complete(prompt):
            active.set()
            release.wait(2)
            return REPLY

        candidate = route(complete=Mock(side_effect=complete))
        chat = Chat((candidate,))
        results = []
        worker = threading.Thread(target=lambda: results.append(self.ask(chat)))
        self.addCleanup(worker.join, 2)
        worker.start()
        try:
            self.assertTrue(active.wait(2))
            self.assertEqual(self.ask(chat)["state"], "busy")
        finally:
            release.set()
        worker.join(2)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["state"], "answered")
        candidate.complete.assert_called_once()

    def test_fresh_route_is_pinned_by_identity_not_callback_object(self):
        original, refreshed = route(), route()
        preferred = route("preferred")
        discover = Mock(side_effect=[(original,), (preferred, refreshed)])
        chat = Chat(discover=discover)

        first = self.ask(chat)
        second = self.ask(chat, "Continue", first["session"])

        self.assertEqual(second["route"], "primary")
        self.assertFalse(second["provider_changed"])
        self.assertEqual(
            [request.args for request in discover.call_args_list], [("test-scope",)] * 2
        )
        original.complete.assert_called_once()
        refreshed.complete.assert_called_once()
        preferred.complete.assert_not_called()
        self.assertEqual(
            refreshed.complete.call_args.args[0].summary[0].answer, REPLY.answer
        )

    def test_changed_identity_does_not_inherit_pin(self):
        original = route()
        replacement = replace(route(), model="new-model")
        preferred = route("preferred")
        chat = Chat(
            discover=Mock(
                side_effect=[(original,), (preferred, replacement), (replacement,)]
            )
        )

        first = self.ask(chat)
        second = self.ask(chat, "Continue", first["session"])
        self.assertEqual(second["route"], "preferred")
        self.assertTrue(second["provider_changed"])
        replacement.complete.assert_not_called()
        third = self.ask(chat, "Keep going", first["session"])
        self.assertEqual(third["model"], "new-model")
        self.assertTrue(third["provider_changed"])
        original.complete.assert_called_once()

    def test_confirmed_decline_moves_to_other_account_and_preserves_grounding(self):
        original = route(account="shared")
        declined = route(
            account="shared", complete=Mock(side_effect=Rejected("throttled"))
        )
        same_account = route("same-account", account="shared")
        alternate = route("alternate")
        discover = Mock(side_effect=[(original,), (same_account, alternate, declined)])
        chat = Chat(discover=discover)

        first = self.ask(chat)
        second = self.ask(chat, "Continue", first["session"])

        self.assertEqual(second["route"], "alternate")
        self.assertEqual(second["previous_provider"], "Fixture primary")
        self.assertTrue(second["provider_changed"])
        declined.complete.assert_called_once()
        same_account.verify.assert_not_called()
        self.assertEqual(
            alternate.complete.call_args.args[0].summary[0].answer, REPLY.answer
        )

    def test_automatic_switch_restricts_context_to_current_approved_evidence(self):
        original = route(private=True)
        unavailable = route(
            private=True, verify=Mock(return_value=Admission("disabled"))
        )
        public = route("public")
        chat = Chat(discover=Mock(side_effect=[(original,), (unavailable, public)]))

        first = self.ask(chat)
        second = self.ask(chat, "Continue", first["session"])

        self.assertEqual(second["route"], "public")
        prompt = public.complete.call_args.args[0]
        self.assertEqual(prompt.summary, ())
        self.assertNotIn("Private fixture value", repr(prompt))

    def test_explicit_choice_and_safe_decline_cannot_bypass_budget(self):
        unavailable = route(complete=Mock(side_effect=Rejected("exhausted")))
        backup = route("backup")
        for selected, status in (("primary", "exhausted"), (None, "budget_exhausted")):
            with self.subTest(selected=selected):
                chat = Chat(
                    discover=lambda project: (unavailable, backup), requests_per_hour=1
                )
                self.assertEqual(self.ask(chat, route=selected)["state"], status)
        backup.verify.assert_not_called()

    def test_uncertain_billed_and_invalid_results_never_switch(self):
        for complete, expected in (
            (Mock(side_effect=TimeoutError("private diagnostic")), "uncertain"),
            (Mock(return_value=replace(REPLY, cost=1)), "unexpected_billing"),
            (
                Mock(return_value=replace(REPLY, references=("unbound",))),
                "insufficient_evidence",
            ),
        ):
            with self.subTest(expected=expected):
                primary = route(complete=complete)
                backup = route("backup")
                discover = Mock(return_value=(primary, backup))
                chat = Chat(discover=discover)
                result = self.ask(chat)
                self.assertEqual(result["state"], expected)
                self.assertNotIn("private diagnostic", repr(result))
                if expected == "uncertain":
                    self.assertEqual(
                        self.ask(chat, route="backup")["state"], "uncertain"
                    )
                    discover.assert_called_once()
                backup.complete.assert_not_called()

    def test_reservation_teardown_decline_after_completion_is_uncertain(self):
        @contextmanager
        def reserve(account):
            self.assertEqual(account, OpenRouter.account)
            yield True
            raise Rejected("busy")

        delivery = route(account=OpenRouter.account)
        backup = route("backup")
        discover = lambda project: (delivery, backup)
        result = self.ask(Chat(discover=discover))
        self.assertEqual(result["route"], "backup")
        delivery.verify.assert_not_called()
        backup.complete.reset_mock()

        result = self.ask(Chat(discover=discover, reserve=reserve))
        self.assertEqual(result["state"], "uncertain")
        delivery.complete.assert_called_once()
        backup.complete.assert_not_called()

    def test_failed_discovery_uses_static_routes_and_never_uses_stale_routes(self):
        original = route()
        backup = route("static")
        discover = Mock(
            side_effect=[(original,), RuntimeError("private discovery failure"), ()]
        )
        chat = Chat((backup,), discover=discover)
        first = self.ask(chat)
        second = self.ask(chat, "Continue", first["session"])
        self.assertEqual(second["route"], "static")
        self.assertTrue(second["provider_changed"])
        self.assertEqual(self.ask(chat, route="primary")["state"], "ineligible")
        original.complete.assert_called_once()
        backup.complete.assert_called_once()

    def test_discovery_is_bounded_and_static_names_are_reserved(self):
        dynamic = route()
        for bad in ([], (dynamic, dynamic), (None,), (dynamic,) * 17):
            with self.subTest(bad=bad):
                self.assertEqual(
                    self.ask(Chat(discover=Mock(return_value=bad)))["state"], "unknown"
                )
        dynamic.approve.assert_not_called()
        static = route()
        result = self.ask(Chat((static,), discover=lambda project: (dynamic,)))
        self.assertEqual(result["state"], "answered")
        static.complete.assert_called_once()
        dynamic.complete.assert_not_called()

    def test_discovery_requires_evidence_session_and_remaining_budget(self):
        discover = Mock(return_value=(route(),))
        chat = Chat(discover=discover, requests_per_hour=1)
        self.assertEqual(self.ask(chat, evidence={})["state"], "insufficient_evidence")
        discover.assert_not_called()
        first = self.ask(chat)
        self.assertEqual(
            self.ask(chat, "Continue", first["session"])["state"], "budget_exhausted"
        )
        with self.assertRaises(LookupError):
            chat.ask(
                "different-actor",
                "test-scope",
                "New question",
                EVIDENCE,
                first["session"],
            )
        discover.assert_called_once_with("test-scope")

    def test_fresh_alias_cannot_race_an_active_account(self):
        active, release = threading.Event(), threading.Event()

        def complete(prompt):
            active.set()
            self.assertTrue(release.wait(2))
            return REPLY

        first = route(account="shared", complete=complete)
        alias = route("alias", account="shared")
        chat = Chat(discover=Mock(side_effect=[(first,), (alias,)]))
        outcomes = []
        worker = threading.Thread(target=lambda: outcomes.append(self.ask(chat)))
        worker.start()
        try:
            self.assertTrue(active.wait(2))
            self.assertEqual(self.ask(chat, "Different question")["state"], "busy")
        finally:
            release.set()
            worker.join(2)
        self.assertEqual([result["state"] for result in outcomes], ["answered"])
        alias.approve.assert_not_called()


class OpenRouterFreeTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError))
        self.client = OpenRouter("fixture-only", Mock())
        self.calls = []
        self.posts = []
        self.account = {
            "limit": 0,
            "include_byok_in_limit": True,
            "expires_at": None,
            "free_model_daily_requests": {"remaining": 3},
        }
        self.row = {
            "architecture": {"output_modalities": ["text"]},
            "pricing": {"prompt": "0", "completion": "0"},
            "supported_parameters": ["tools", "max_tokens"],
            "context_length": 65_536,
        }
        self.model = "fixture/model:free"
        self.provider = "Test endpoint"
        self.client._request = self.request
        self.held = False
        self.lost = False

    @contextmanager
    def reserve(self, account):
        self.assertEqual(account, OpenRouter.account)
        self.held = True
        try:
            yield True
        finally:
            self.held = False

    def request(self, path, body=None):
        self.assertTrue(self.held)
        self.calls.append(path)
        if path == "key":
            return {"data": self.account}
        if path == "models/user":
            return {"data": [{"id": self.model, **self.row}]}
        if path == f"models/{self.model}/endpoints":
            return {
                "data": {
                    "id": self.model,
                    "endpoints": [{"tag": "fixture", "status": 0, **self.row}],
                }
            }
        self.assertEqual(path, "chat/completions")
        self.posts.append(body)
        if self.lost:
            raise _Unavailable("lost acknowledgement")
        return {
            "model": self.model,
            "provider": self.provider,
            "usage": {"cost": 0, "is_byok": False},
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {
                        "content": json.dumps(
                            {"answer": REPLY.answer, "references": REPLY.references}
                        )
                    },
                }
            ],
        }

    def candidate(self):
        return openrouter_free_route(
            self.client,
            key="fixture",
            model=self.model,
            endpoint="fixture",
            reported_provider=self.provider,
            projects=frozenset({"test-scope"}),
            approve=lambda actor, project, prompt: True,
        )

    def ask(self, chat):
        return chat.ask("operator", "test-scope", "What is Free quota?", EVIDENCE)

    def test_free_account_requires_a_real_reservation_and_uses_no_tools(self):
        unavailable = self.ask(Chat((self.candidate(),)))
        self.assertEqual(unavailable["state"], "ineligible")
        self.assertEqual(self.calls, [])
        answer = self.ask(Chat((self.candidate(),), reserve=self.reserve))
        self.assertEqual(answer["state"], "answered")
        self.assertEqual(answer["provider"], "OpenRouter")
        (request,) = self.posts
        self.assertNotIn("tools", request)
        self.assertNotIn("Private fixture value", repr(request))
        self.assertEqual(request["provider"]["only"], ["fixture"])
        self.assertFalse(request["provider"]["allow_fallbacks"])
        self.assertEqual(set(request["provider"]["max_price"].values()), {0})

    def test_verified_exhaustion_sends_no_question(self):
        self.account["free_model_daily_requests"]["remaining"] = 0
        result = self.ask(Chat((self.candidate(),), reserve=self.reserve))
        self.assertEqual(result["state"], "exhausted")
        self.assertEqual(self.posts, [])

    def test_unacknowledged_request_is_not_repeated(self):
        self.lost = True
        chat = Chat((self.candidate(),), reserve=self.reserve)
        self.assertEqual(self.ask(chat)["state"], "uncertain")
        self.assertEqual(self.ask(chat)["state"], "uncertain")
        self.assertEqual(len(self.posts), 1)
