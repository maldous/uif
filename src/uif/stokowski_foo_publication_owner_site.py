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
