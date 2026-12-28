"""Standalone offline contract checks for the integrated reviewed-watch gate."""
import copy
import hashlib
import json
import runpy
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch


INTEGRATED = Path(__file__).resolve().parent


class ReviewedWatch(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="reviewed-watch-")
        self.addCleanup(self.temp.cleanup)
        self.publisher = Path(self.temp.name) / "publisher"
        shutil.copytree(INTEGRATED, self.publisher, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        self.module = runpy.run_path(str(self.publisher / "finish-document"))
        self.glob = self.module["verify_watch_binding"].__globals__

    def receiver(self):
        custody = runpy.run_path(str(self.publisher / "custody_receiver.py"))
        root = Path(self.temp.name) / "custody"
        root.mkdir(mode=0o700)
        authority = custody["Authority"](root, boot_id="fixture-boot")
        token = authority.acquire("fixture.owner", eligible=True, ttl_seconds=60)
        return custody["Receiver"](authority, token)

    @staticmethod
    def settlement(stage, authority, review, proof):
        authority_sha = hashlib.sha256(json.dumps(authority, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        review_sha = hashlib.sha256(json.dumps({key: review[key] for key in
            ("runID", "agentSessionID", "reviewedHead", "reviewedTree")},
            sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        material_sha = hashlib.sha256(json.dumps({"authority_sha256": authority_sha,
            "review_sha256": review_sha, "held_operation_key": proof["operation_key"],
            "stage": {key: stage[key] for key in ("base", "head", "tree", "branch")}},
            sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        operation = ("linear-publication", "issue", "run-author", stage["branch"], stage["head"],
                     "d" * 40, "state", "Done")
        return {"stage": stage, "status": "settled", "operation": list(operation),
                "authority_sha256": authority_sha, "review_sha256": review_sha,
                "held_operation_key": proof["operation_key"], "material_sha256": material_sha,
                "receipt_sha256": "c" * 64}

    def test_ordinary_watch_needs_only_its_explicit_route_grant(self):
        binding = {"route": {"key": "ordinary"}}
        config = {"routes": {"ordinary": {"ordinary_watch": True, "profile": "owner"}},
                  "profiles": {"owner": {}}}
        with patch.dict(self.glob, owner_route_config=lambda: config):
            self.module["verify_watch_binding"](binding, {}, {})

    def test_reviewed_binding_requires_exact_file_authority_then_reaches_review(self):
        digest = hashlib.sha256(b"launcher").hexdigest()
        binding = {"identifier": "NOVA-7", "route": {
            "key": "reviewed", "reviewer_profile": "reviewer", "source_evidence_only": False,
            "retained_only": False, "source_roots": [], "source_paths": ["docs/a.md"],
            "trusted_launcher": "ignored"},
            "source_authority": {"paths": ["docs/a.md"], "roots": []}}
        config = {"routes": {"reviewed": {"reviewed_watch": "independent-source-v1",
                   "reviewer_profile": "reviewer"}}, "profiles": {}}
        staged = {"head": "a" * 40, "tree": "b" * 40, "branch": "feature/nova-7"}
        seen = []
        replacements = dict(
            owner_route_config=lambda: config,
            reviewed_ordinary_handoff_launcher=lambda got, record: got == digest and record is binding,
            evidence_transport_file=lambda _: b"launcher",
            public_selector=lambda _: "original",
            verify_public_stage=lambda *_: staged,
            read=lambda _: [],
            verify_watch_review=lambda *args: seen.append(args),
            ORDINARY_HANDOFF_LAUNCHER_SHA256=digest,
        )
        with patch.dict(self.glob, **replacements):
            self.module["verify_watch_binding"](binding, {"ID": "issue"}, {"runID": "run-author"})
        self.assertEqual(seen, [(binding, {"runID": "run-author"}, staged, [])])
        bad = copy.deepcopy(binding)
        bad["route"]["source_roots"] = ["docs"]
        with patch.dict(self.glob, **replacements), self.assertRaises(SystemExit):
            self.module["verify_watch_binding"](bad, {"ID": "issue"}, {"runID": "run-author"})

    def test_owner_held_watch_admits_source_without_invoking_preparer_or_review(self):
        digest = hashlib.sha256(b"launcher").hexdigest()
        descriptor = {"schema": "receipt/deferred-v2", "actor": "fixture.owner",
                      "contract_sha256": "a" * 64, "verifier_sha256": "b" * 64}
        route = {"key": "reviewed", "reviewer_profile": "reviewer", "public_source": True,
                 "exact_source_paths": True, "source_roots": [], "source_paths": ["docs/a.md"],
                 "deferred_receipt_adapter": descriptor, "trusted_launcher": "ignored"}
        binding = {"identifier": "NOVA-7", "route": route,
                   "source_authority": {"paths": ["docs/a.md"], "roots": []}}
        config = {"routes": {"reviewed": {"reviewed_watch": "independent-source-v1",
                   "reviewer_profile": "reviewer", "bind_launcher_config": True,
                   "deferred_launcher_sha256": digest}}, "profiles": {}}
        item, run = {"ID": "issue"}, {"runID": "run-author"}
        check = Mock()
        review = Mock(side_effect=AssertionError("review must follow owner validation"))
        with patch.dict(self.glob, owner_route_config=lambda: config,
                        reviewed_ordinary_handoff_launcher=lambda *_: True,
                        evidence_transport_file=lambda _: b"launcher",
                        deferred_owner_descriptor=lambda _: {"schema": "owner"},
                        verify_public_stage=check, verify_watch_review=review,
                        public_selector=lambda _: "original"):
            self.assertTrue(self.module["verify_watch_binding"](binding, item, run, admit_owner=True))
            check.assert_called_once_with("original", item, run, admit_owner=True)
            with self.assertRaisesRegex(SystemExit, "protected publisher"):
                self.module["verify_watch_binding"](binding, item, run)
        self.assertEqual(check.call_count, 1)
        review.assert_not_called()

    def test_composed_admission_reaches_owner_held_gate_before_preparation(self):
        digest = hashlib.sha256(b"launcher").hexdigest()
        descriptor = {"schema": "receipt/deferred-v2", "actor": "fixture.owner",
                      "contract_sha256": "a" * 64, "verifier_sha256": "b" * 64}
        item = {"ID": "issue", "Identifier": "NOVA-7", "State": "In Review",
                "TeamID": "team", "TeamKey": "NOVA"}
        run = {"Status": "succeeded", "runID": "run-author", "publicationPending": {"stage": "exact"}}
        binding = {"identifier": "NOVA-7", "route": {
            "key": "fixture", "reviewer_profile": "reviewer", "public_source": True,
            "exact_source_paths": True, "source_evidence_only": False, "retained_only": False,
            "source_roots": [], "source_paths": ["docs/a.md"],
            "deferred_receipt_adapter": descriptor, "trusted_launcher": "ignored"},
            "source_authority": {"paths": ["docs/a.md"], "roots": []}}
        config = {"routes": {"fixture": {"reviewed_watch": "independent-source-v1",
                  "reviewer_profile": "reviewer", "bind_launcher_config": True,
                  "deferred_launcher_sha256": digest}}, "profiles": {}}
        stage = Mock(return_value={"stage": "admitted"})
        with patch.dict(self.glob, _GENERIC_ORIGINALS={"fixture": binding},
                        owner_route_config=lambda: config, pending=lambda _: False,
                        public_selector=lambda _: "fixture", native_route_for_item=lambda _: None,
                        native_routes_for_item=lambda _: (), enrolled_team=lambda *_: {"id": "team", "key": "NOVA"},
                        deferred_owner_descriptor=lambda _: {"schema": "owner"},
                        evidence_transport_file=lambda _: b"launcher",
                        reviewed_ordinary_handoff_launcher=lambda *_: True,
                        verify_public_stage=stage):
            self.assertEqual(self.module["ordinary_source_admission"](item, run, "In Review"),
                             ("public", "fixture"))
        self.assertEqual(stage.call_args_list,
                         [call("fixture", item, run, admit_owner=True),
                          call("fixture", item, run, admit_owner=True)])

    def test_owner_scope_requires_authenticated_current_tracker_record(self):
        branch = "feature/nova-7"
        item = {"ID": "issue", "Identifier": "NOVA-7", "TeamID": "team", "ProjectID": "project",
                "BranchName": branch, "State": "In Review", "Title": "Exact title",
                "Description": "Exact owner scope"}
        authority = {"issue_id": "issue", "team_id": "team", "project_id": "project",
                     "owner_id": "owner", "repository": "https://example.invalid/test/repo.git",
                     "paths": ["docs/a.md"], "description_sha256": hashlib.sha256(item["Description"].encode()).hexdigest()}
        binding = {"issue_id": "issue", "identifier": "NOVA-7", "branch_name": branch,
                   "source_authority": authority}
        page = {"nodes": [], "pageInfo": {"hasNextPage": False}}
        remote = {
            "viewer": {"id": "owner"},
            "issue": {"id": "issue", "identifier": "NOVA-7", "branchName": branch,
                      "description": item["Description"], "title": item["Title"],
                      "state": {"name": "In Review"}, "team": {"id": "team", "key": "NOVA"},
                      "project": {"id": "project"}, "creator": {"id": "owner"},
                      "assignee": {"id": "owner"}, "delegate": None, "archivedAt": None,
                      "trashed": False, "history": copy.deepcopy(page),
                      "children": copy.deepcopy(page), "inverseRelations": copy.deepcopy(page)},
        }
        spec = {"source_owner_id": "owner", "team_id": "team", "team_key": "NOVA", "project_id": "project"}
        run = {"Title": item["Title"]}
        reader = Mock(return_value=remote)
        with patch.dict(self.glob, linear=reader):
            observed, scope = self.module["fresh_deferred_owner_scope"](binding, item, run, spec)
            self.assertEqual(observed, authority)
            self.assertEqual(scope, {**authority, "identifier": item["Identifier"]})
        self.assertEqual(reader.call_args.kwargs, {"id": item["ID"], "_timeout": 4})
        alternatives = (
            ("description", "Changed"),
            ("branchName", "feature/replacement"),
            ("state", {"name": "Done"}),
            ("delegate", {"id": "another"}),
            ("assignee", {"id": "another"}),
            ("assignee", None),
            ("history", {"nodes": [{"updatedDescription": True, "actorId": "another"}], "pageInfo": page["pageInfo"]}),
            ("children", {"nodes": [], "pageInfo": {"hasNextPage": True}}),
            ("inverseRelations", {"nodes": [{"type": "blocks", "issue": {"state": {"type": "started"}}}], "pageInfo": page["pageInfo"]}),
        )
        for key, value in alternatives:
            changed = copy.deepcopy(remote)
            changed["issue"][key] = value
            with self.subTest(field=key), patch.dict(self.glob, linear=Mock(return_value=changed)):
                with self.assertRaisesRegex(SystemExit, "custody changed"):
                    self.module["fresh_deferred_owner_scope"](binding, item, run, spec)

    def test_protected_owner_handoff_requires_exact_review_and_readback(self):
        item = {"ID": "issue", "Identifier": "NOVA-7"}
        run = {"runID": "run-author", "agentSessionID": "author-session"}
        stage = {"base": "e" * 40, "tree": "b" * 40, "head": "a" * 40,
                 "branch": "feature/nova-7"}
        proof = {"operation_key": "d" * 64}
        review = {"runID": "run-review", "agentSessionID": "review-session",
                  "reviewedHead": stage["head"], "reviewedTree": stage["tree"]}
        reviewed = (stage, proof, review)
        ack = self.settlement(stage, {}, review, proof)
        route = {"key": "fixture"}
        binding = {"route": route}
        preflight = Mock(return_value=("public", "original"))
        receiver = self.receiver()
        def advance(_stage, *, current_scope, receiver, review_evidence):
            self.assertEqual(_stage, stage)
            self.assertEqual(current_scope(), ({}, {}))
            receiver.perform(tuple(ack["operation"]), lambda: None,
                             verify=lambda key: (key, "observed"), authorize=lambda: current_scope())
            return ack
        advance = Mock(side_effect=advance)
        observe = Mock(return_value=ack)
        module = {"read_owner_validation_profile": lambda: {"fixture": True},
                  "build_owner_held_preparer": lambda **_: "held-preparer",
                  "advance_owner_source": advance, "read_owner_source_effect": observe}
        checked = Mock(side_effect=[stage, reviewed])
        replacements = dict(_GENERIC_ORIGINALS={"original": binding},
            source_watch_admission=preflight, owner_route_config=lambda: {"routes": {"fixture": {}}},
            deferred_owner_descriptor=lambda _: {"schema": "fixture"},
            deferred_owner_module=lambda *_: module, verify_public_stage=checked,
            fresh_deferred_owner_scope=lambda *_: ({}, {}))
        publish = self.module["continue_deferred_owner"]
        with patch.dict(self.glob, **replacements):
            with self.assertRaisesRegex(SystemExit, "receiver unavailable"):
                publish("original", item, run, receiver=None)
            preflight.assert_not_called()
            result = publish("original", item, run, receiver=receiver)
        self.assertEqual(result["status"], "settled")
        self.assertEqual(checked.call_args_list[0].kwargs,
                         {"prepare_deferred": True, "owner_held_preparer": "held-preparer"})
        self.assertEqual(checked.call_args_list[1].kwargs, {"with_owner_review": True})
        self.assertEqual(advance.call_args.kwargs["receiver"], receiver)
        self.assertEqual(advance.call_args.kwargs["review_evidence"],
                         {"author": run, "reviewer": review, "operation_key": proof["operation_key"]})
        observe.assert_called_once_with(stage, ack)
        advance.reset_mock()
        with patch.dict(self.glob, **{**replacements, "verify_public_stage":
                                     Mock(side_effect=[stage, SystemExit("review missing")])}):
            with self.assertRaisesRegex(SystemExit, "review missing"):
                publish("original", item, run, receiver=receiver)
        advance.assert_not_called()
        observe.return_value = {**ack, "operation": [*ack["operation"][:-1], "Still"]}
        with patch.dict(self.glob, **{**replacements, "verify_public_stage": Mock(side_effect=[stage, reviewed])}):
            with self.assertRaisesRegex(SystemExit, "destination readback"):
                publish("original", item, run, receiver=receiver)

    def test_done_owner_handoff_only_reads_exact_retained_effect(self):
        stage = {"base": "e" * 40, "head": "a" * 40, "tree": "b" * 40,
                 "branch": "feature/nova-7"}
        item = {"ID": "issue", "Identifier": "NOVA-7", "State": "Done"}
        run = {"runID": "run-author"}
        proof = {"operation_key": "d" * 64}
        review = {"runID": "run-review", "agentSessionID": "review-session",
                  "reviewedHead": stage["head"], "reviewedTree": stage["tree"]}
        ack = self.settlement(stage, {"owner_id": "owner"}, review, proof)
        admission = Mock(return_value=("public", "selected"))
        owner_scope = Mock(return_value=({"owner_id": "owner"}, {"identifier": "NOVA-7"}))
        receiver = self.receiver()
        receiver.perform(tuple(ack["operation"]), lambda: None, verify=lambda key: (key, "observed"))
        readback = Mock(return_value=ack)
        prepare = Mock(side_effect=AssertionError("prepared after settlement"))
        advance = Mock(side_effect=AssertionError("sent after settlement"))
        stage_check = Mock(return_value=(stage, proof, review))
        module = {"read_owner_source_effect": readback,
                  "build_owner_held_preparer": prepare, "advance_owner_source": advance}
        done = self.module["continue_deferred_owner_done"]
        with patch.dict(self.glob, ordinary_source_admission=admission,
                        _GENERIC_ORIGINALS={"selected": {"route": {"key": "fixture"}}},
                        owner_route_config=lambda: {"routes": {"fixture": {}}},
                        deferred_owner_descriptor=lambda _: {"schema": "fixture"},
                        fresh_deferred_owner_scope=owner_scope,
                        deferred_owner_module=lambda *_: module, verify_public_stage=stage_check):
            result = done("selected", item, run, receiver=receiver)
            self.assertEqual(result["action"], "no replay")
            self.assertEqual(readback.call_args_list[0], call(stage, None))
            self.assertEqual(readback.call_args_list[1], call(stage, ack))
            admission.assert_called_once_with(item, run, "Done")
            stage_check.assert_called_once_with("selected", item, run, with_owner_review=True)
            self.assertEqual([call.kwargs for call in owner_scope.call_args_list],
                             [{"expected_state": "Done"}, {"expected_state": "Done"}])
            readback.return_value = {**ack, "stage": {"head": "d" * 40}}
            with self.assertRaisesRegex(SystemExit, "settlement acknowledgement"):
                done("selected", item, run, receiver=receiver)
            readback.return_value = ack
            guarded = Mock()
            other = tuple([*ack["operation"][:5], "e" * 40, *ack["operation"][6:]])
            with self.assertRaisesRegex(SystemExit, "receiver operation differs"):
                done("selected", item, run, receiver=guarded, expected_operation=other)
            guarded.inspect.assert_not_called()
        prepare.assert_not_called()
        advance.assert_not_called()

    def test_timer_reconciles_two_exact_owner_effects_without_replaying(self):
        custody = runpy.run_path(str(self.publisher / "custody_receiver.py"))
        root = Path(self.temp.name) / "timer-custody"
        root.mkdir(mode=0o700)
        authority = custody["Authority"](root, boot_id="fixture-boot")
        original = custody["EnrolledInvocationReceiver"](authority, "fixture-original", ttl_seconds=20)
        recovery = custody["EnrolledInvocationReceiver"](authority, "fixture-recovery", ttl_seconds=20)
        scope = {"owner_id": "fixture-owner"}
        held = {"operation_key": "e" * 64}
        operations = {}
        acks = {}
        sources = {}
        routes = {}
        def lost_reply():
            raise TimeoutError("synthetic lost acknowledgement")

        send = Mock(side_effect=lost_reply)
        for number, head in [(7, "a"), (8, "b")]:
            identifier = f"NOVA-{number}"
            uid = f"00000000-0000-0000-0000-{number:012d}"
            selector = f"original-{uid}"
            stage = {"head": head * 40, "tree": "c" * 40, "base": "e" * 40,
                     "branch": f"feature/nova-{number}"}
            item = {"ID": uid, "Identifier": identifier, "State": "Done"}
            run = {"runID": "run-author"}
            review = {"runID": "run-review", "agentSessionID": "review-session",
                      "reviewedHead": stage["head"], "reviewedTree": stage["tree"]}
            ack = self.settlement(stage, scope, review, held)
            ack["operation"][1] = uid
            operation = tuple(ack["operation"])
            operations[operation] = (selector, item, run)
            acks[stage["branch"]] = ack
            sources[selector] = (stage, held, review)
            routes[selector] = {"route": {"key": "fixture-owner-route"}}
            with self.assertRaises(TimeoutError):
                original.perform(operation, send)

        def observe(stage, previous):
            ack = acks[stage["branch"]]
            if previous is not None:
                self.assertEqual(previous, ack)
            return ack

        ordinary = Mock(side_effect=AssertionError("ordinary transport was called"))
        prepare = Mock(side_effect=AssertionError("preparer was called"))
        advance = Mock(side_effect=AssertionError("effect was replayed"))
        owner_module = {"read_owner_source_effect": observe,
                        "build_owner_held_preparer": prepare, "advance_owner_source": advance}
        recover = self.module["recover_originals"]
        with patch.dict(self.glob, recovery_route=lambda op: operations[op][0] + "_linear",
                        source_done_context=lambda op: operations[op][1:],
                        ordinary_source_admission=lambda item, *_: ("public", f"original-{item['ID']}"),
                        _GENERIC_ORIGINALS=routes,
                        owner_route_config=lambda: {"routes": {"fixture-owner-route": {}}},
                        deferred_owner_descriptor=lambda _: {"schema": "fixture"},
                        fresh_deferred_owner_scope=lambda *_, **__: (scope, {}),
                        deferred_owner_module=lambda *_: owner_module,
                        verify_public_stage=lambda selected, *_, **__: sources[selected]):
            invalid = acks["feature/nova-8"]
            original_digest = invalid["material_sha256"]
            invalid["material_sha256"] = "f" * 64
            self.assertEqual(recover(recovery, observe_linear_original=ordinary, source_done_only=True),
                             {"reconciled": 1, "held": 1, "deferred": 0})
            self.assertEqual([recovery.inspect(op) for op in operations], ["settled", "sending"])
            invalid["material_sha256"] = original_digest
            self.assertEqual(recover(recovery, observe_linear_original=ordinary, source_done_only=True),
                             {"reconciled": 1, "held": 0, "deferred": 0})
            self.assertEqual(recover(recovery, observe_linear_original=ordinary, source_done_only=True),
                             {"reconciled": 0, "held": 0, "deferred": 0})
        self.assertEqual([recovery.inspect(op) for op in operations], ["settled", "settled"])
        self.assertEqual(send.call_count, 2)
        ordinary.assert_not_called()
        prepare.assert_not_called()
        advance.assert_not_called()

    def test_automatic_routes_only_bound_done_readback_and_in_review_handoff(self):
        route = {"key": "fixture"}
        binding = {"route": route}
        done_item = {"Identifier": "NOVA-7", "State": "Done"}
        review_item = {"Identifier": "NOVA-7", "State": "In Review"}
        bound = {"Status": "succeeded", "runID": "run", "publicationPending": {"stage": "exact"}}
        unbound = {"Status": "succeeded", "runID": "run"}
        done = Mock(return_value={"action": "no replay"})
        handoff = Mock(return_value={"status": "prepared"})
        admission = Mock(side_effect=SystemExit("protected intent unavailable"))
        wake = Mock(side_effect=AssertionError("automatic owner route must not wake a service"))
        common = dict(
            read=lambda _: {"Issues": {"id": done_item}}, latest=lambda: {"NOVA-7": unbound},
            pending=lambda _: False, offmenu_ordinary_selected=lambda *_: False,
            public_selector=lambda _: "fixture", native_route_for_item=lambda _: None,
            _GENERIC_ORIGINALS={"fixture": binding},
            deferred_owner_descriptor=lambda _: {"schema": "fixture"},
            ordinary_source_admission=admission, continue_deferred_owner_done=done,
            continue_deferred_owner=handoff,
        )
        with patch.dict(self.glob, **common), patch.object(self.glob["subprocess"], "run", wake), \
             patch("builtins.print"):
            self.module["automatic"]()
        admission.assert_called_once_with(done_item, unbound, "Done")
        done.assert_not_called()
        handoff.assert_not_called()
        wake.assert_not_called()

        common["read"] = lambda _: {"Issues": {"id": done_item}}
        common["latest"] = lambda: {"NOVA-7": bound}
        with patch.dict(self.glob, **common), patch.object(self.glob["subprocess"], "run", wake), \
             patch("builtins.print"):
            self.module["automatic"](selected="NOVA-7", effect_receiver="receiver")
        done.assert_called_once_with("fixture", done_item, bound, receiver="receiver")
        handoff.assert_not_called()
        wake.assert_not_called()

        common["read"] = lambda _: {"Issues": {"id": review_item}}
        common["latest"] = lambda: {"NOVA-7": bound}
        with patch.dict(self.glob, **common), patch.object(self.glob["subprocess"], "run", wake), \
             patch("builtins.print"):
            self.module["automatic"](selected="NOVA-7", effect_receiver="receiver")
        handoff.assert_called_once_with("fixture", review_item, bound, receiver="receiver")
        wake.assert_not_called()

        admission = Mock(return_value=("public", "fixture"))
        output = Mock()
        common["ordinary_source_admission"] = admission
        with patch.dict(self.glob, **common), patch.object(self.glob["subprocess"], "run", wake), \
             patch("builtins.print", output):
            self.module["automatic"](ordinary_source_only=True)
        admission.assert_called_once_with(review_item, bound, "In Review")
        output.assert_called_once_with(
            '{"issue": "NOVA-7", "run": "run", "held": "deferred-owner-receiver-required"}', flush=True)
        handoff.assert_called_once()
        wake.assert_not_called()

    def test_source_watch_wakes_only_verified_ordinary_fresh_predecessor(self):
        item = {"Identifier": "NOVA-9", "State": "In Review"}
        run = {"Status": "succeeded", "runID": "run-author",
               "publicationPending": {"stage": "exact"}}
        binding = {"route": {"key": "ordinary"}}
        wake = Mock()
        with patch.dict(self.glob,
                        read=lambda _: {"Issues": {"id": item}},
                        latest=lambda: {"NOVA-9": run}, pending=lambda _: False,
                        offmenu_ordinary_selected=lambda *_: False,
                        public_selector=lambda _: "ordinary",
                        _GENERIC_ORIGINALS={"ordinary": binding},
                        deferred_owner_descriptor=lambda _: None,
                        source_watch_admission=lambda *_: ("public", "ordinary")), \
                patch.object(self.glob["subprocess"], "run", wake):
            self.module["automatic"](ordinary_source_only=True)
        wake.assert_called_once_with(["systemctl", "--user", "start", "--no-block",
                                      "uif-publish@NOVA-9.service"], check=True)

    def test_fresh_predecessor_rejects_deferred_route_before_wake(self):
        binding = {"identifier": "NOVA-9", "route": {
            "reviewer_profile": "reviewer", "deferred_receipt_adapter": {}},
            "source_authority": {}}
        with patch.dict(self.glob, adopted_review_binding_source=self.module["adopted_review_binding_source"]):
            self.assertIsNone(self.module["fresh_review_predecessor"](
                binding, {"runID": "run-author"}, {"branch": "feature/nova-9"}, []))

    def test_invalid_owner_route_does_not_abort_an_unrelated_publication_scan(self):
        items = {
            key: {"Identifier": key, "State": state}
            for key, state in (("NOVA-7", "Done"), ("NOVA-8", "In Review"), ("ORBIT-1", "In Review"))
        }
        runs = {key: {"Status": "succeeded", "runID": key, "publicationPending": {"stage": "exact"}}
                for key in items}
        bindings = {key: {"route": {"key": key}} for key in items}

        def descriptor(route):
            if route["key"].startswith("NOVA"):
                raise ValueError("invalid enrolled descriptor")
            return None

        admission = Mock()
        wake = Mock()
        output = Mock()
        with patch.dict(self.glob, read=lambda _: {"Issues": items}, latest=lambda: runs,
                        pending=lambda _: False, offmenu_ordinary_selected=lambda *_: False,
                        public_selector=lambda item: item["Identifier"], _GENERIC_ORIGINALS=bindings,
                        _PUBLIC_TRANSPORTS={"ORBIT-1": "public"}, deferred_owner_descriptor=descriptor,
                        verify_public_stage=admission), patch.object(self.glob["subprocess"], "run", wake), \
                patch("builtins.print", output):
            self.module["automatic"]()
        admission.assert_called_once_with("ORBIT-1", items["ORBIT-1"], runs["ORBIT-1"])
        wake.assert_called_once_with(["systemctl", "--user", "start", "--no-block",
                                      "uif-publish@ORBIT-1.service"], check=True)
        self.assertEqual([json.loads(entry.args[0])["issue"] for entry in output.call_args_list],
                         ["NOVA-7", "NOVA-8"])

    def test_review_requires_distinct_approved_exact_stage(self):
        key = "NOVA-7"
        run = {"runID": "run-author", "agentSessionID": "author-session"}
        staged = {"head": "a" * 40, "tree": "b" * 40, "branch": "feature/nova-7"}
        binding = {"identifier": key, "route": {"reviewer_profile": "reviewer"},
                   "native_stages": {"review:reviewer": {
                       "role_profile": "reviewer", "session": "review-session",
                       "run_id": "run-review", "profile": "review-profile"}}}
        review = {"Identifier": key, "runID": "run-review", "Kind": "reviewer", "Status": "succeeded",
                  "nativeClaimStage": "review:reviewer", "profileName": "reviewer", "reviewVerdict": "approve",
                  "agentSessionID": "review-session", "nativeOriginalRunID": "run-review",
                  "nativeProviderProfile": "review-profile", "reviewedHead": staged["head"],
                  "reviewedTree": staged["tree"], "branchName": staged["branch"], "repositoryRoute": {"native": "exact"}}
        history = [{"Identifier": key, "runID": "run-author", "Status": "succeeded"}, review]
        seen = []
        with patch.dict(self.glob, native_route_history=lambda *args, **kwargs: seen.append((args, kwargs))):
            self.module["verify_watch_review"](binding, run, staged, history)
        self.assertEqual(seen[0][0][0], binding)
        self.assertEqual(seen[0][0][1], review["repositoryRoute"])
        self.assertEqual(seen[0][1], {"active_feedback": True})
        bad = copy.deepcopy(history)
        bad[-1]["agentSessionID"] = run["agentSessionID"]
        with patch.dict(self.glob, native_route_history=lambda *_a, **_k: self.fail("unexpected acceptance")), self.assertRaises(SystemExit):
            self.module["verify_watch_review"](binding, run, staged, bad)


if __name__ == "__main__":
    unittest.main()
