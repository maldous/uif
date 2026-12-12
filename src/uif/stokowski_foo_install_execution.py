"""Join an enrolled dynamic installer to independent probe and evidence owners.

The durable notice carries only ProbeOriginalLocator. Site enrollment supplies
all ports, including the result of bind_dynamic_publish_installer and the
independent installed-source observer. This module issues no receipts or grants.
"""
from dataclasses import asdict
import math

from .handoff_store import digest, require
from .stokowski_control_normal_delivery import NormalDeliveryContinuation
from .stokowski_foo_deployment_owner_originals import bind_foo_deployment_owner_originals
from .stokowski_foo_deployment_evidence_writer import bind_enrolled_foo_deployment_evidence_writer
from .stokowski_foo_independent_probe import InstalledSourceObservation
from .stokowski_foo_independent_probe_owner import (
    ProbeOriginalLocator, bind_protected_probe_original_reader,
)
from .stokowski_foo_independent_probe_service import bind_foo_probe_publish_client
from .stokowski_foo_normal_install_handoff import OutcomeUnknown
from .stokowski_normal_terminal_completion import continuation_fingerprint


def bind_foo_install_execution(*, install, input_root, publisher_enrollment_sha256,
        install_root, probe_root, install_enrollment_sha256, probe_enrollment_sha256,
        profile_path, profile_sha256, destination, evidence_root, observe_current_claim,
        observe_installed_source, observe_canonical, clock):
    """Return execute(locator) -> FooDeploymentReadback for a durable notice.

    install is the enrolled bind_dynamic_publish_installer result. Source and
    current-claim readers must be independently enrolled by the site. Duplicate
    notices reconcile the same install/probe originals, including lost replies;
    never supply a new operation to recover an uncertain outcome. The probe
    owner's durable reservation, rather than process-local state, fences probes.
    Exceptions leave acknowledgement and retry with the existing notice owner.
    """
    require(all(callable(p) for p in (install, observe_current_claim,
        observe_installed_source, observe_canonical, clock)), 'foo_install_execution_ports')
    read = bind_protected_probe_original_reader(input_root=input_root,
        publisher_enrollment_sha256=publisher_enrollment_sha256)
    observe_install, observe_probe = bind_foo_deployment_owner_originals(
        install_root=install_root, probe_root=probe_root,
        install_enrollment_sha256=install_enrollment_sha256,
        probe_enrollment_sha256=probe_enrollment_sha256)
    trigger = bind_foo_probe_publish_client(profile_path=profile_path, profile_sha256=profile_sha256)

    def execute(locator):
        require(type(locator) is ProbeOriginalLocator, 'foo_install_execution_locator')
        proof = read(locator)

        def current():
            now = clock()
            require(type(proof) is NormalDeliveryContinuation
                and continuation_fingerprint(proof) == locator.continuation_sha256
                and proof.claim.project == 'UIF'
                and proof.claim.attempt_id == dict(proof.stage_attempts).get('publish')
                and proof.candidate.binding.repo == destination.repository
                and type(now) in (int, float) and math.isfinite(now)
                and now < proof.claim.lease.expires_at
                and read(locator) == proof and observe_current_claim(proof) == proof.claim,
                'foo_install_execution_current')

        current()
        original = install(proof, locator.operation)
        current()
        installed = observe_install(proof, locator.operation)

        def source_current():
            current()
            source = observe_installed_source(destination)
            require(type(source) is InstalledSourceObservation
                and source.selected == installed.selected
                and source.repository == installed.formation['repository']
                and source.source_commit == installed.formation['source_commit']
                and source.release_sha256 == installed.formation['release_sha256']
                and source.entry_sha256 == installed.entry_sha256
                and source.install_original_sha256 == digest(original)
                and observe_install(proof, locator.operation) == installed,
                'foo_install_execution_source')
            current()

        source_current()

        def probe(p, deployed):
            require(p == proof, 'foo_install_execution_proof')
            source_current()
            try:
                return observe_probe(p, deployed)
            except FileNotFoundError:
                # Retry only this locator through the owner's durable one-shot
                # protocol. Never infer no-start from a missing reply/receipt.
                source_current()
                try:
                    trigger(locator)
                except Exception as failure:
                    source_current()
                    try:
                        return observe_probe(p, deployed)
                    except FileNotFoundError:
                        raise OutcomeUnknown('probe reply uncertain; reconcile same original') from failure
                source_current()
                return observe_probe(p, deployed)

        writer = bind_enrolled_foo_deployment_evidence_writer(destination=destination,
            evidence_root=evidence_root, observe_install=observe_install,
            observe_canonical=observe_canonical, observe_probe=probe)
        result = writer(proof, locator.operation)
        current()
        return result

    return execute
