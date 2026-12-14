from dataclasses import asdict, replace
from http.server import BaseHTTPRequestHandler
import os
import socketserver
from threading import Thread
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import test_stokowski_foo_writable_policy as policy_fixture
import test_ordinary_control_launch as binding_fixture
from uif.effect_authority import (ClaimFence, Lease, LeaseReceipt, ObserverIdentity, ReleaseRequest,
                                  transition_request_sha256, lease_request_sha256)
from uif.handoff_store import Hold, decode, digest, wire
from uif.stokowski_cloudflare.native_composition import NativeComposition
from uif.stokowski_cloudflare.ordinary_foo_control_site import bind_stopped_author_owner as bind_control_owner
from uif.stokowski_cloudflare.ordinary_foo_native_site import (
    FooNativeMaterial, bind_stopped_author_owner as bind_native_owner,
)
from uif.stokowski_cloudflare.ordinary_role_assembly import EnrolledAssembly
from uif.stokowski_cloudflare.remote_authority import AuthorityUnavailable, UnixAuthorityTransport
from uif.stokowski_cloudflare.shared_admission import NativeClaim
from uif.stokowski_control_normal_delivery import ApprovedNormalDeliveryPlan, NormalDeliveryGrant
from uif.stokowski_control_stopped_author import (
    AuthorWorkspaceQuiescence, NativeAuthorNoStart, RetainedAuthorReservation, bind_stopped_author_control,
)
from uif.stokowski_foo_stopped_author_evidence import bind_foo_stopped_author_evidence
from uif.stokowski_foo_stopped_author_maintenance import (
    run_foo_stopped_author_control, run_foo_stopped_author_control_from_enrollment,
    run_foo_stopped_author_native,
)
from uif.stokowski_native_stopped_author_release import bind_native_stopped_author_release
from uif.stokowski_foo_enrolled_workspace_freeze import EnrolledWriterWorkspace
from uif.stokowski_writable_author_runtime import author_admission_record, author_no_start_record


class StoppedAuthorTest(TestCase):
    def setUp(self):
        self.p = p = policy_fixture.FooWritablePolicyTest()
        p.setUp()
        self.addCleanup(p.doCleanups)
        f = binding_fixture.ControlLaunchTest()
        f.setUp()
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.journal = Path(tmp.name)
        self.first = p.approved.grant
        self.native_identity = replace(f.binding.identity, session_id=self.first.worker_session)
        self.control_identity = f.binding.control_identity
        self.grant_sha = digest(self.first.body()["grant"])
        self.transport = object.__new__(UnixAuthorityTransport)
        self.transport.request = self.read
        native_uid = 1001 if os.geteuid() == 1000 else 1000
        self.binding = replace(f.binding, transport=self.transport, identity=self.native_identity,
                               control_uid=os.geteuid(), native_uid=native_uid,
                               native_endpoint=replace(f.binding.native_endpoint, uid=native_uid),
                               installation_sha256=p.installation, decision_root=self.journal,
                               baseline=replace(f.binding.baseline, installation_sha256=p.installation),
                               expected_coordinator_epoch=p.assignment.expected_coordinator_epoch,
                               workspace_roots={p.hint.project: p.root})
        stages = (("investigate", self.first.attempt_id), ("independent-review", "review"), ("publish", "publish"))
        self.plan = ApprovedNormalDeliveryPlan(p.admission, NormalDeliveryGrant(
            self.first, "terminal-operation", stages, True, False))
        self.request = req = p.admission.assignment.claim(self.native_identity)
        fence = ClaimFence(req.scope, req.source, self.native_identity.session_id, req.expected_coordinator_epoch,
                           1, "test-lease", req.authority.authority_id,
                           req.authority.deployment_sha256, req.authority.policy_sha256)
        lease = Lease(fence, 1000)
        self.initial = asdict(LeaseReceipt(req.kind, req.request_id, lease_request_sha256(req), lease))
        self.held = RetainedAuthorReservation(NativeClaim(p.hint.project, self.first.attempt_id, lease),
                                              "active", req.request_id, self.grant_sha)
        self.baseline = "e" * 64
        raw = author_admission_record(p.admission, fence, self.baseline)
        self.admission_sha = digest(raw)
        self.native = NativeAuthorNoStart(req.request_id, wire(raw), wire(author_no_start_record(
            p.admission, fence, self.baseline, "confirmed-not-invoked")), False, 0)
        self.observer = ObserverIdentity("workspace", "a" * 64, "b" * 64, "independent-workspace")
        writer = EnrolledWriterWorkspace(self.admission_sha, p.admission.workspace,
                                         p.admission.workspace_directory, "fixture-writer", 10, 11, True, True)
        self.quiet = AuthorWorkspaceQuiescence(self.observer, writer, self.baseline)
        self.receipt, self.sent, self.reads = None, [], []
        self.ack = "normal"
        self.clock = 1100
        self.status_role = "control"
        self.operation = self.action()

    def action(self):
        return bind_stopped_author_control(binding=self.binding, read_retained_plan=lambda _: self.plan,
            read_current_original=lambda _: self.held, read_native_no_start=lambda *_: self.native,
            workspace_observer=self.observer, read_quiescence=lambda _: self.quiet,
            submit_stopped=self.submit, clock=lambda: self.clock)

    def read(self, path, body=None, **kwargs):
        self.reads.append((path, body))
        if path == "/v1/status":
            return {**asdict(self.control_identity), "role": self.status_role,
                    "installation_sha256": self.p.installation, "commissioned_sha256": self.p.installation,
                    "coordinator_epoch": self.binding.expected_coordinator_epoch, "stopped": False}
        if path == "/v1/ordinary/delivery/initial-original":
            self.assertEqual(body, {"original": self.first.body()})
            return {"grant_sha256": self.grant_sha}
        self.assertEqual(path, "/v1/transition/original")
        if body["request_id"] == self.request.request_id:
            self.assertEqual(body["session_id"], self.native_identity.session_id)
            return self.initial
        self.assertEqual(body["session_id"], self.control_identity.session_id)
        return self.receipt

    def submit(self, operation, lease, payload):
        d = decode(payload)
        self.sent.append((operation, d))
        self.assertTrue((self.journal / (operation + ".completion")).exists())
        self.assertEqual(lease, self.held.claim.lease)
        if self.ack != "missing":
            self.receipt = {"completion": {"fence": d["fence"], "accepted": False, "receipt_sha256": digest(d)}}
        if self.ack != "normal":
            raise AuthorityUnavailable("fixture_lost_ack")

    def run_original(self, action=None, hint=None):
        return (action or self.operation)(hint or self.p.hint, self.first.attempt_id,
                                         self.request.request_id, self.admission_sha)

    def test_exact_negative_completion_and_restart_do_not_resubmit(self):
        stopped, completion = self.run_original()
        self.assertEqual(stopped["disposition"], "stopped-before-author")
        self.assertFalse(completion.accepted)
        self.assertEqual(completion.receipt_sha256, digest(stopped))
        self.assertEqual(self.run_original(self.action()), (stopped, completion))
        self.assertEqual(len(self.sent), 1)
        self.assertNotIn("/v1/release", [path for path, _ in self.reads])

    def test_lost_ack_recovers_only_from_authority(self):
        self.ack = "lost"
        _, completion = self.run_original()
        self.assertFalse(completion.accepted)
        self.assertEqual(len(self.sent), 1)

    def test_unconfirmed_original_is_never_resent(self):
        self.ack = "missing"
        for operation in (self.operation, self.action()):
            with self.assertRaisesRegex(Hold, "stopped_author_receipt_unconfirmed"):
                self.run_original(operation)
        self.assertEqual(len(self.sent), 1)

    def test_live_or_replaced_lease_held(self):
        self.clock = 999
        with self.assertRaisesRegex(Hold, "stopped_author_current_original"):
            self.run_original()
        self.clock = 1100
        lease = self.held.claim.lease
        self.held = replace(self.held, claim=replace(self.held.claim,
            lease=replace(lease, fence=replace(lease.fence, generation=2))))
        with self.assertRaisesRegex(Hold, "stopped_author_current_original"):
            self.run_original()
        self.assertFalse(self.sent)

    def test_unknown_send_and_changed_workspace_held(self):
        native = self.native
        for sent, count in ((None, 0), (True, 0), (False, 1), (False, False)):
            self.native = replace(native, provider_sent=sent, launch_count=count)
            with self.assertRaisesRegex(Hold, "stopped_author_no_start"):
                self.run_original()
        self.native = native
        self.quiet = replace(self.quiet, writer=replace(self.quiet.writer, quiescent=False))
        with self.assertRaisesRegex(Hold, "stopped_author_workspace_busy"):
            self.run_original()
        self.assertFalse(self.sent)

    def test_claim_receipt_must_match_exact_original(self):
        self.initial["request_sha256"] = "0" * 64
        with self.assertRaises(Hold):
            self.run_original()
        self.assertFalse(self.sent)

    def test_receipt_cannot_rebind_to_changed_evidence(self):
        self.run_original()
        self.quiet = replace(self.quiet, writer=replace(self.quiet.writer, writer_invocation="other-writer"))
        with self.assertRaisesRegex(Hold, "stopped_author_receipt_unconfirmed"):
            self.run_original()
        self.assertEqual(len(self.sent), 1)

    def test_other_project_cannot_use_binding(self):
        with self.assertRaisesRegex(Hold, "stopped_author_hint"):
            self.run_original(hint=replace(self.p.hint, project="OTHER"))
        self.assertFalse(self.reads)
        self.assertFalse(self.sent)


    def test_enrolled_control_identity_is_required(self):
        self.status_role = "native"
        with self.assertRaisesRegex(Hold, "ordinary_control_launch_authority"):
            self.run_original()
        self.assertEqual(self.reads, [("/v1/status", None)])
        self.assertFalse(self.sent)

    def test_changed_no_start_evidence_before_submission_stays_held(self):
        observations = iter((self.native, replace(self.native, provider_sent=True)))
        run = bind_stopped_author_control(binding=self.binding, read_retained_plan=lambda _: self.plan,
            read_current_original=lambda _: self.held, read_native_no_start=lambda *_: next(observations),
            workspace_observer=self.observer, read_quiescence=lambda _: self.quiet,
            submit_stopped=self.submit, clock=lambda: self.clock)
        with self.assertRaisesRegex(Hold, "stopped_author_no_start"):
            self.run_original(run)
        self.assertFalse(self.sent)

    def evidence_fixture(self):
        def envelope(role, session, payload):
            return dict(schema='uif.foo-stopped-author-observation/1', role=role,
                        session_id=session, installation_sha256=self.p.installation,
                        admission_original_sha256=self.admission_sha, payload=payload)
        native = asdict(self.native)
        native.update(admission_original=self.native.admission_original.decode(),
                      no_start_original=self.native.no_start_original.decode())
        quiet = asdict(self.quiet)
        quiet['writer']['workspace'] = str(self.quiet.writer.workspace)
        quiet['writer']['workspace_directory'] = list(self.quiet.writer.workspace_directory)
        records = {
            'native': envelope('native', self.native_identity.session_id, native),
            'workspace': envelope('workspace', self.observer.session_id, quiet),
        }
        manifest = dict(schema='uif.foo-stopped-author-enrollment/1', binding=dict(
            installation_sha256=self.p.installation, control_session=self.control_identity.session_id,
            fence=asdict(self.held.claim.lease.fence), scope_sha256=self.p.hint.scope_sha256,
            admission_original_sha256=self.admission_sha, workspace_observer=asdict(self.observer)),
            evidence=dict(control='1'*64, **{role: digest(row) for role, row in records.items()}),
            read_sha256='2'*64, attest_sha256='3'*64)
        def load(path, *, secret):
            self.assertTrue(secret)
            role = path.stem.removeprefix('stopped-author-')
            if role == 'enrollment':
                return manifest
            if role not in records:
                raise FileNotFoundError(path)
            return records[role]
        return manifest, records, load

    def test_enrolled_readers_require_two_role_pinned_observations(self):
        manifest, records, load = self.evidence_fixture()
        with patch('uif.stokowski_foo_stopped_author_evidence.protected_record', side_effect=load):
            no_start, observer, workspace = bind_foo_stopped_author_evidence(
                directory=self.journal, enrollment_sha256=digest(manifest),
                installation_sha256=self.p.installation, control_session=self.control_identity.session_id,
                native_session=self.native_identity.session_id)
            self.assertEqual(observer, self.observer)
            self.assertEqual(no_start(self.first.attempt_id, self.request.request_id), self.native)
            self.assertEqual(workspace(self.admission_sha), self.quiet)
            with self.assertRaisesRegex(Hold, 'evidence_native'):
                no_start('different-attempt', self.request.request_id)
            with self.assertRaisesRegex(Hold, 'evidence_workspace'):
                workspace('0'*64)
            records['native']['payload']['launch_count'] = False
            with self.assertRaisesRegex(Hold, 'evidence_observation'):
                no_start(self.first.attempt_id, self.request.request_id)
            records['workspace']['session_id'] = self.native_identity.session_id
            with self.assertRaisesRegex(Hold, 'evidence_observation'):
                workspace(self.admission_sha)
            del records['workspace']
            with self.assertRaises(FileNotFoundError):
                workspace(self.admission_sha)

    def maintenance_target(self):
        return dict(schema='uif.foo-stopped-author-maintenance-original/1',
                    installation_sha256=self.p.installation,
                    release_sha256=self.binding.release_binding_sha256,
                    hint=asdict(self.p.hint), attempt_id=self.first.attempt_id,
                    claim_request_id=self.request.request_id,
                    admission_original_sha256=self.admission_sha,
                    fence_sha256=digest(asdict(self.held.claim.lease.fence)))

    def test_control_owner_factory_uses_exact_authority_wire_and_reconciles(self):
        scope_read = "/v1/ordinary/delivery/stopped-author/read"
        scope_attest = "/v1/ordinary/delivery/stopped-author/attest"

        def transport(path, body=None, **kwargs):
            if path == scope_read:
                self.assertEqual(body, asdict(self.p.hint))
                return asdict(self.held)
            if path == scope_attest:
                self.assertEqual(set(body), {"installation_sha256", "session_id", "request_id",
                                             "lease", "stopped_predecessor"})
                self.assertEqual(body["installation_sha256"], self.binding.installation_sha256)
                self.assertEqual(body["session_id"], self.control_identity.session_id)
                self.assertEqual(body["lease"], asdict(self.held.claim.lease))
                self.submit(body["request_id"], self.held.claim.lease, wire(body["stopped_predecessor"]))
                return {"reply": "not-authoritative"}
            return self.read(path, body, **kwargs)

        # Keep the real client's allowlist, body serialization, error mapping
        # and absence handling in the test. Only the connection is a fixture.
        client = UnixAuthorityTransport('/fixture/control.sock', peer_uid=0, directory_uid=0)
        binding = replace(self.binding, transport=client)

        def connection(_timeout):
            conn, response = Mock(), Mock()
            conn.getresponse.return_value = response
            response.getheader.return_value = 'application/json'

            def request(method, path, *, body, headers):
                self.assertEqual(method, 'GET' if path == '/v1/status' else 'POST')
                decoded = None if body is None else decode(body)
                try:
                    value = transport(path, decoded)
                except AuthorityUnavailable as exc:
                    raise OSError('fixture: acknowledgement lost') from exc
                if value is None:
                    self.assertEqual(path, '/v1/transition/original')
                    response.status = 404
                    response.read.return_value = wire({'error': 'original_transition_absent'})
                else:
                    response.status = 200
                    response.read.return_value = wire(value)

            conn.request.side_effect = request
            return conn

        with patch.object(client, '_connection', side_effect=connection):
            assembly = EnrolledAssembly('control', os.geteuid(), os.getegid(),
                binding.release_binding_sha256, binding.installation_sha256, ())
            args = dict(binding=binding, read_retained_plan=lambda _: self.plan,
                        read_native_no_start=lambda *_: self.native, workspace_observer=self.observer,
                        read_quiescence=lambda _: self.quiet, clock=lambda: self.clock)
            for bad in (replace(assembly, role='native'),
                        replace(assembly, release_sha256='0' * 64),
                        replace(assembly, installation_sha256='0' * 64)):
                with self.assertRaisesRegex(Hold, 'foo_stopped_author_control_owner'):
                    bind_control_owner(assembly=bad, **args)
            target = self.maintenance_target()
            path = self.journal / 'target.json'
            def run(row, pin):
                with patch('uif.stokowski_foo_stopped_author_maintenance.protected_record',
                           return_value=row) as protected:
                    result = run_foo_stopped_author_control(assembly=assembly, target_path=path,
                                                           target_sha256=pin, **args)
                    protected.assert_called_once_with(path)
                    return result
            wrong = target | {'fence_sha256': '0' * 64}
            with self.assertRaisesRegex(Hold, 'foo_stopped_author_target_pin'):
                run(wrong, digest(target))
            with self.assertRaisesRegex(Hold, 'stopped_author_original_fence'):
                run(wrong, digest(wrong))
            self.assertEqual(self.sent, [])
            self.ack = "lost"
            manifest, _, read_evidence = self.evidence_fixture()
            def run_enrolled():
                with patch('uif.stokowski_foo_stopped_author_maintenance.protected_record',
                           return_value=target), patch(
                           'uif.stokowski_foo_stopped_author_evidence.protected_record', side_effect=read_evidence):
                    return run_foo_stopped_author_control_from_enrollment(assembly=assembly, target_path=path,
                        target_sha256=digest(target), binding=binding, read_retained_plan=lambda _: self.plan,
                        evidence_directory=self.journal, enrollment_sha256=digest(manifest), clock=lambda: self.clock)
            stopped, completion = run_enrolled()
            self.assertEqual(completion.receipt_sha256, digest(stopped))
            self.assertEqual(run_enrolled(), (stopped, completion))
            self.assertEqual(len(self.sent), 1)


    def test_native_release_looks_up_pinned_negative_original_after_lost_ack(self):
        _, completion = self.run_original()
        request = ReleaseRequest(self.native_identity, completion, digest({'release': asdict(completion)}))
        sent = []
        def call(path, body=None, allow_absent=False, **kwargs):
            if path == '/v1/status':
                return self.native_status()
            self.assertEqual(body, {'request_id': request.request_id, 'completion': asdict(completion)})
            if path.endswith('/release-original'):
                self.assertTrue(allow_absent)
                return None if not sent else {'request_id': request.request_id, 'request_kind': request.kind,
                    'request_sha256': transition_request_sha256(request), 'completion': asdict(completion)}
            self.assertTrue((self.journal / (request.request_id + '.stopped-author-release')).is_file())
            sent.append(path)
            raise AuthorityUnavailable('fixture_lost_ack')
        self.transport.request = call
        def bind(value=completion):
            return bind_native_stopped_author_release(transport=self.transport, identity=self.native_identity,
                journal_root=self.journal, installation_sha256=self.p.installation, observe_disposition=lambda: value)
        self.assertEqual(bind()().completion, completion)
        self.assertEqual(bind()().completion, completion)
        self.assertEqual(len(sent), 1)
        with self.assertRaisesRegex(Hold, 'stopped_author_native_release_disposition'):
            bind(replace(completion, accepted=True))()

    def test_native_release_uncertain_absence_leaves_one_original_without_second_send(self):
        _, completion = self.run_original()
        self.transport.request = Mock(side_effect=lambda path, *_, **__: self.native_status()
                                      if path == '/v1/status' else None)
        for _ in range(2):
            release = bind_native_stopped_author_release(transport=self.transport, identity=self.native_identity,
                journal_root=self.journal, installation_sha256=self.p.installation,
                observe_disposition=lambda: completion)
            with self.assertRaisesRegex(Hold, 'stopped_author_native_release_unconfirmed'):
                release()
        calls = [call.args[0] for call in self.transport.request.call_args_list]
        self.assertEqual(calls.count('/v1/ordinary/delivery/stopped-author/release'), 1)


    def native_status(self):
        return {**asdict(self.native_identity), 'role': 'native',
                'installation_sha256': self.p.installation, 'commissioned_sha256': self.p.installation}

    def test_native_release_foreign_realm_fails_before_the_original_lookup(self):
        _, completion = self.run_original()
        self.transport.request = Mock(return_value=self.native_status() | {'commissioned_sha256': '0' * 64})
        release = bind_native_stopped_author_release(transport=self.transport, identity=self.native_identity,
            journal_root=self.journal, installation_sha256=self.p.installation,
            observe_disposition=lambda: completion)
        with self.assertRaisesRegex(Hold, 'stopped_author_native_release_realm'):
            release()
        self.transport.request.assert_called_once_with('/v1/status')


    def test_native_release_client_runs_through_actual_unix_transport(self):
        _, completion = self.run_original()
        expected = ReleaseRequest(self.native_identity, completion, digest({'release': asdict(completion)}))
        status = self.native_status()
        effects = []
        receipt = {'request_id': expected.request_id, 'request_kind': expected.kind,
                   'request_sha256': transition_request_sha256(expected), 'completion': asdict(completion)}

        class Fixture(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def respond(self, code, result):
                raw = wire(result)
                self.send_response(code)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                self.respond(200, status)

            def do_POST(self):
                body = decode(self.rfile.read(int(self.headers['Content-Length'])))
                if body != {'request_id': expected.request_id, 'completion': asdict(completion)}:
                    return self.respond(409, {'error': 'fixture_unexpected_release'})
                if self.path.endswith('/release-original'):
                    return self.respond(200, receipt) if effects else self.respond(
                        404, {'error': 'original_transition_absent'})
                if self.path != '/v1/ordinary/delivery/stopped-author/release':
                    return self.respond(404, {'error': 'fixture_wrong_route'})
                effects.append(body)
                self.respond(200, receipt)

        path = self.journal / 'native.sock'
        with socketserver.UnixStreamServer(str(path), Fixture) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                transport = UnixAuthorityTransport(path, peer_uid=os.geteuid(), directory_uid=os.geteuid())
                uid = os.geteuid()
                control_uid = 983 if uid != 983 else 984
                native = FooNativeMaterial(self.binding.release_binding_sha256, self.p.installation,
                    uid, control_uid, self.binding.projects, self.binding.workspace_roots,
                    self.journal, replace(self.binding.native_endpoint, uid=control_uid))
                assembly = EnrolledAssembly('native', uid, os.getegid(),
                    native.release_binding_sha256, native.installation_sha256, ())
                composition = NativeComposition(
                    SimpleNamespace(transport=transport, identity=self.native_identity), self.journal / 'install')
                with patch.object(composition, 'installation', return_value={}) as read_installation:
                    for bad in (replace(assembly, role='control'), replace(assembly, uid=control_uid),
                                replace(assembly, installation_sha256='0' * 64)):
                        with self.assertRaisesRegex(Hold, 'foo_stopped_author_native_owner'):
                            bind_native_owner(assembly=bad, material=native, composition=composition,
                                              observe_disposition=lambda: completion)
                    read_installation.assert_not_called()
                    target = self.maintenance_target()
                    path = self.journal / 'target.json'
                    def read(hint, attempt, request, admission):
                        self.assertEqual((hint, attempt, request, admission), (
                            self.p.hint, self.first.attempt_id, self.request.request_id, self.admission_sha))
                        return completion
                    def run(row=target):
                        with patch('uif.stokowski_foo_stopped_author_maintenance.protected_record',
                                   return_value=row):
                            return run_foo_stopped_author_native(assembly=assembly, material=native,
                                composition=composition, target_path=path, target_sha256=digest(row),
                                read_enrolled_disposition=read)
                    with self.assertRaisesRegex(Hold, 'foo_stopped_author_disposition_target'):
                        run(target | {'fence_sha256': '0' * 64})
                    self.assertEqual(effects, [])
                    self.assertEqual(run().completion, completion)
                    self.assertEqual(run().completion, completion)
                    read_installation.side_effect = Hold('authority_installation_changed')
                    with self.assertRaisesRegex(Hold, 'authority_installation_changed'):
                        run()
                self.assertEqual(len(effects), 1)
            finally:
                server.shutdown()
                thread.join(timeout=2)


    def test_native_release_transient_preflight_failure_does_not_strand_intent(self):
        _, completion = self.run_original()
        expected = ReleaseRequest(self.native_identity, completion, digest({'release': asdict(completion)}))
        status_reads, sent = [], []
        def call(path, *_, **__):
            if path == '/v1/status':
                status_reads.append(path)
                if len(status_reads) == 3:
                    raise AuthorityUnavailable('fixture_preflight')
                return self.native_status()
            if path.endswith('/release-original'):
                return None if not sent else {'request_id': expected.request_id, 'request_kind': expected.kind,
                    'request_sha256': transition_request_sha256(expected), 'completion': asdict(completion)}
            sent.append(path)
        self.transport.request = call
        run = bind_native_stopped_author_release(transport=self.transport, identity=self.native_identity,
            journal_root=self.journal, installation_sha256=self.p.installation,
            observe_disposition=lambda: completion)
        with self.assertRaisesRegex(AuthorityUnavailable, 'fixture_preflight'):
            run()
        self.assertFalse(list(self.journal.glob('*.stopped-author-release')))
        self.assertEqual(sent, [])
        self.assertEqual(run().completion, completion)
        self.assertEqual(run().completion, completion)
        self.assertEqual(len(sent), 1)

    def test_native_release_readback_rejects_numeric_booleans_and_boolean_generation(self):
        _, completion = self.run_original()
        expected = ReleaseRequest(self.native_identity, completion, digest({'release': asdict(completion)}))
        for change in ({'accepted': 0}, {'fence': {**asdict(completion.fence), 'generation': True}}):
            raw = {'request_id': expected.request_id, 'request_kind': expected.kind,
                   'request_sha256': transition_request_sha256(expected),
                   'completion': {**asdict(completion), **change}}
            self.transport.request = Mock(side_effect=lambda path, *_, **__: self.native_status()
                                          if path == '/v1/status' else raw)
            run = bind_native_stopped_author_release(transport=self.transport, identity=self.native_identity,
                journal_root=self.journal, installation_sha256=self.p.installation,
                observe_disposition=lambda: completion)
            with self.assertRaisesRegex(Hold, 'stopped_author_native_release_receipt'):
                run()
            self.assertEqual([c.args[0] for c in self.transport.request.call_args_list],
                ['/v1/status', '/v1/ordinary/delivery/stopped-author/release-original', '/v1/status'])
