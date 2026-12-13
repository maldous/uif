"""Read normal publication evidence on the enrolled Native owner loop.

This reader does not set Linear state, run a deployment or issue a grant.
"""
import asyncio
from dataclasses import asdict, replace

from .handoff_store import require
from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from .stokowski_foo_publication_completion import observe_publication_completion
from .stokowski_normal_delivery_native import current_verified_delivery


def bind_foo_publication_owner_site(*, composition, publication, owner_for,
                                    read_deployment, read_probe, timeout=55):
    """Return the async settlement reader and the authenticated listener's adapter."""
    require(all(callable(port) for port in (owner_for, read_deployment, read_probe))
            and type(timeout) is int and 1 <= timeout <= 60, "foo_publication_owner_binding")

    async def current(hint):
        require(type(hint) is OrdinaryAdmissionCandidate and hint.project == "UIF",
                "foo_publication_owner_locator")
        pair = await asyncio.to_thread(current_verified_delivery, composition, hint.issue_id)
        require(pair is not None, "foo_publication_owner_claim")
        proof, claim = pair
        proof = replace(proof, claim=claim)
        require(proof.assignment.scope_sha256 == hint.scope_sha256
                and proof.assignment.scope.key.issue_id == hint.issue_id
                and claim.attempt_id == dict(proof.stage_attempts)["publish"],
                "foo_publication_owner_original")
        return proof

    async def capture(hint, proof=None):
        selected = await current(hint)
        require(proof is None or selected == proof, "foo_publication_owner_original")
        owner, loop = owner_for(hint)
        require(owner.project_name == "UIF" and asyncio.get_running_loop() is loop,
                "foo_publication_owner_loop")
        binding = selected.candidate.binding

        async def read_publication(expected):
            require(expected == selected and await current(hint) == selected,
                    "foo_publication_owner_original")
            issue = await owner._ensure_linear_client().fetch_issue(hint.issue_id, owner.cfg.tracker.project_slug)
            require(issue is not None and issue.id == hint.issue_id and issue.identifier == binding.issue
                    and publication.scope(issue) == hint.scope_sha256, "foo_publication_owner_issue")
            stage = owner._states_for(issue).get("publish")
            require(stage is not None and type(stage.publication) is dict
                    and stage.publication.get("role") == "publish", "foo_publication_owner_stage")
            record = await asyncio.to_thread(publication.accepted, selected.workspace, issue, binding.run,
                                             owner._delivery_authority(stage.publication))
            require(type(record) is dict and record.get("binding") == asdict(binding)
                    and record.get("acceptance_kind") is None, "foo_publication_owner_binding_changed")
            comments = await owner._publication_comments(issue.id)
            intent = record.get("publication_intent")
            require(type(intent) is dict and publication.tracked_acceptance(record, comments) is True
                    and publication.tracked_intent(record, comments) == intent,
                    "foo_publication_owner_review_or_intent")
            canonical = await asyncio.to_thread(publication.canonical, selected.workspace, record)
            require(await current(hint) == selected, "foo_publication_owner_original")
            return intent["operation"], canonical

        return await observe_publication_completion(selected, read_publication=read_publication,
            read_deployment=read_deployment, read_probe=read_probe)

    def observe(hint):
        _, loop = owner_for(hint)
        require(loop.is_running() and not loop.is_closed(), "foo_publication_owner_loop")
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        require(running is not loop, "foo_publication_owner_listener_loop")
        request = asyncio.run_coroutine_threadsafe(capture(hint), loop)
        try:
            return request.result(timeout=timeout)
        except TimeoutError:
            request.cancel()
            raise

    return capture, observe


def bind_foo_publication_deployment_readers(*, evidence_root, verify_live_deployment):
    """Read the deployment owner's independently recorded release and probe.

    The path is derived from the immutable reviewed formation. The selected
    live destination verifier still has to prove the recorded release.
    """
    from pathlib import Path
    from .effect_authority import pinned_sha
    from .handoff_store import digest
    from .stokowski_cloudflare.remote_authority import protected_record

    require(isinstance(evidence_root, Path) and evidence_root.is_absolute()
            and ".." not in evidence_root.parts and callable(verify_live_deployment),
            "foo_publication_deployment_owner")

    def selected(proof):
        binding = proof.candidate.binding
        formation = {"issue_id": binding.issue_id, "scope_sha256": binding.scope_sha256,
                     "repository": binding.repo, "run": binding.run, "candidate": binding.candidate}
        require(proof.assignment.scope.key.issue_id == binding.issue_id
                and proof.assignment.scope_sha256 == binding.scope_sha256
                and proof.assignment.source.repository == binding.repo,
                "foo_publication_deployment_formation")
        row = protected_record(evidence_root / ("deployment-" + digest(formation) + ".json"))
        require(type(row) is dict and set(row) == {"schema", "formation", "deployment", "probe_sha256"}
                and row["schema"] == "uif.foo-publication-deployment-record/1"
                and row["formation"] == formation and type(row["deployment"]) is dict
                and row["deployment"].get("installation_sha256") == proof.installation_sha256,
                "foo_publication_deployment_record")
        probe_pin = pinned_sha(row["probe_sha256"])
        return row["deployment"], probe_pin

    async def read_deployment(proof):
        deployment, pin = await asyncio.to_thread(selected, proof)
        require(await verify_live_deployment(proof, deployment) is True,
                "foo_publication_live_deployment")
        require(await asyncio.to_thread(selected, proof) == (deployment, pin),
                "foo_publication_deployment_record_changed")
        return deployment

    async def read_probe(proof, deployment):
        chosen, pin = await asyncio.to_thread(selected, proof)
        require(chosen == deployment, "foo_publication_deployment_record_changed")
        record = await asyncio.to_thread(protected_record, evidence_root / ("probe-" + pin + ".json"))
        require(type(record) is dict and digest(record) == pin,
                "foo_publication_probe_record_changed")
        return record

    return read_deployment, read_probe


def bind_foo_publication_runtime(*, config, composition, publication, journal_root,
        event_root, evidence_root, verify_live_deployment, observe_refresh, refresh_source,
        select_standing_source, can_refill, request_refill):
    """Assemble the approved Native mode from the selected production owners."""
    from .stokowski_cloudflare.ordinary_foo_native_site import get_inputs
    from .stokowski_foo_admission_publication_transport import bind_control_systemd_identity
    from .stokowski_foo_normal_owner_configuration import FooNormalOwnerConfiguration
    from .stokowski_foo_normal_terminal_transport import bind_foo_native_normal_terminal_client
    from .stokowski_foo_publication_completion import FooPublicationCompletionJournal
    from .stokowski_foo_publication_settlement import FooPublicationOnlyPorts
    from .stokowski_foo_refill import FooReleaseRefill
    from .stokowski_foo_release_events import FooNativeReleaseEvents
    from .stokowski_normal_terminal_completion import continuation_fingerprint

    require(type(config) is FooNormalOwnerConfiguration and
            all(callable(port) for port in (observe_refresh, refresh_source, select_standing_source,
                                            can_refill, request_refill)),
            "foo_publication_runtime_ports")
    journal = FooPublicationCompletionJournal(journal_root)
    events = FooNativeReleaseEvents(event_root, publication)
    deployment, probe = bind_foo_publication_deployment_readers(
        evidence_root=evidence_root, verify_live_deployment=verify_live_deployment)
    capture, observe = bind_foo_publication_owner_site(composition=composition, publication=publication,
        owner_for=lambda hint: composition.ordinary_native_broker()._owner(hint.project),
        read_deployment=deployment, read_probe=probe)
    attest = bind_foo_native_normal_terminal_client(endpoint=config.control_endpoint,
        native_uid=config.native_workspace_endpoint.uid, release_sha256=config.release_sha256,
        observe_control_process=bind_control_systemd_identity(config.control_unit), publication_only=True)

    async def attest_async(hint, pin):
        return await asyncio.to_thread(attest, hint, pin)

    async def notify(proof, receipt, pin):
        await events.record_publication(proof, receipt, pin)
        # Do not leave a released old in-memory continuation visible to the
        # next formation. A different current original is never removed.
        key = proof.assignment.scope.key.issue_id
        with composition._normal_delivery_lock:
            retained = composition._normal_deliveries.get(key)
            if retained is not None:
                require(continuation_fingerprint(retained[0]) == continuation_fingerprint(proof),
                        "foo_publication_runtime_retire_original")
                del composition._normal_deliveries[key]

    async def read_retained(pin):
        return await asyncio.to_thread(journal.read_original, pin)

    def subscribe(callback):
        return composition.install_normal_release_events(events)(callback)

    enrolled_composition = composition

    def select_site(candidate_site=get_inputs):
        require(callable(candidate_site), "foo_publication_runtime_native_site")

        def selected(*, assembly, stop, composition):
            require(composition is enrolled_composition and assembly.role == "native"
                    and assembly.installation_sha256 == config.installation_sha256
                    and assembly.release_sha256 == config.release_sha256
                    and dict(assembly.endpoints).get("workspace-read") == config.native_workspace_endpoint,
                    "foo_publication_runtime_native_assembly")
            return candidate_site(assembly=assembly, stop=stop, composition=composition,
                                  observe_publication_completion=observe)

        return selected

    return (FooPublicationOnlyPorts(composition, journal, capture, attest_async, notify,
                release_transition=lambda: events.publication_transition(config.native_workspace_endpoint.uid),
                reserve_release=events.record_publication_intent),
            FooReleaseRefill(composition.remote, read_retained, observe_refresh, refresh_source,
                            select_standing_source, can_refill, request_refill, subscribe,
                            publication_completion=True),
            select_site)
