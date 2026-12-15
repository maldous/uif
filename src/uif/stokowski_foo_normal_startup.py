"""Compose the normal Native startup from its enrolled owner ports."""
from dataclasses import dataclass
from pathlib import Path
from hashlib import sha256
from time import monotonic

from .handoff_store import Hold, require
from .stokowski_diagnostics import record_diagnostic, _WORKSPACE_REFUSALS
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from .stokowski_foo_admission_publication_transport import bind_control_systemd_identity
from .stokowski_foo_delivery_site import (
    FooDeliveryPorts, FooDynamicReviewer, FooGitPublisher, FooIndependentReviewer,
)
from .stokowski_foo_normal_owner_configuration import FooNormalOwnerConfiguration
from .stokowski_foo_production_readbacks import bind_bounded_foo_deployment_verifier
from .stokowski_foo_publication_owner_site import bind_foo_publication_runtime


def _read_route(stage, callback, peer, raw, record, *args, emit_when=None):
    """Trace an actual handler result without recording any request fields."""
    started = monotonic()

    def emit(outcome, reason):
        try:
            pin = sha256(raw).hexdigest() if type(raw) is bytes else None
            record_diagnostic("native", stage, outcome, reason, started, operation=pin)
        except Exception:
            pass

    def attributable():
        try:
            return emit_when is None or emit_when() is True
        except Exception:
            return False

    try:
        handled = callback(peer, raw, record, *args)
    except Hold as error:
        code = error.args[0] if len(error.args) == 1 else None
        if attributable():
            emit("hold", code if type(code) is str and code in _WORKSPACE_REFUSALS
                 else "workspace_server_refused")
        raise
    except TimeoutError:
        if attributable():
            emit("timeout", "workspace_socket_timeout")
        raise
    except OSError:
        if attributable():
            emit("unavailable", "workspace_socket_error")
        raise
    if handled is True and attributable():
        emit("observed", "reader_observed")
    return handled


@dataclass(frozen=True)
class FooNormalStartup:
    delivery_ports: FooDeliveryPorts
    native_site: object
    restart_pause: object = None
    held_native: object = None


def bind_foo_normal_native_startup(*, config, composition, publication, mounted_author_site,
        observe_author_original, observe_delivery_candidate, publisher, reviewers=(), reviewer_sources=(),
        deployment_endpoint, deployment_unit, custody_unit, journal_root, event_root, evidence_root,
        observe_refresh, refresh_source, select_standing_source, can_refill, request_refill,
        normal_workspace_reference=None, source_owner_unit=None,
        plan_ready_outbox=None, plan_ready_ack_root=None, restart_units=None, install_notice=None, probe_unit=None,
        held_native=None):
    """Bind every ordinary delivery owner before a Native runtime selects the site.

    This binds existing Author and independent Review ports. It does not invent
    a sender, issue a grant, admit work, or reinterpret an old terminal record.
    The deployment verifier is an authenticated live owner, not a startup flag.
    """
    require(type(config) is FooNormalOwnerConfiguration and type(deployment_endpoint) is OwnerEndpoint
            and deployment_endpoint.path not in {config.publisher_endpoint.path,config.control_endpoint.path,
                                                 config.native_workspace_endpoint.path}
            and type(publisher) is FooGitPublisher
            and publisher.execution.uid == config.native_workspace_endpoint.uid
            and publisher.execution.workspace_root == config.workspace_root
            and type(reviewers) is tuple and type(reviewer_sources) is tuple
            and all(type(r) is FooIndependentReviewer for r in reviewers)
            and all(type(r) is FooDynamicReviewer for r in reviewer_sources)
            and bool(reviewers or reviewer_sources)
            and all(callable(f) for f in (mounted_author_site,observe_author_original,observe_delivery_candidate,
                observe_refresh,refresh_source,select_standing_source,can_refill,request_refill))
            and all(isinstance(p,Path) and p.is_absolute() and p != Path("/") and ".." not in p.parts
                    for p in (journal_root,event_root,evidence_root))
            and len({journal_root,event_root,evidence_root}) == 3,
            "foo_normal_native_startup")
    from .stokowski_cloudflare.ordinary_foo_native_site import get_inputs
    if normal_workspace_reference is not None:
        from .stokowski_foo_normal_owner_configuration import read_foo_normal_owner_configuration
        require(type(normal_workspace_reference) is tuple and len(normal_workspace_reference) == 2
                and read_foo_normal_owner_configuration(*normal_workspace_reference) == config,
                "foo_normal_native_startup_config_reference")
    from .stokowski_foo_normal_git_custody_evidence import bind_native_publication_custody_observer

    verify_live = bind_bounded_foo_deployment_verifier(endpoint=deployment_endpoint,
                                                       observe_owner=bind_control_systemd_identity(deployment_unit))
    settlement, refill, select_site = bind_foo_publication_runtime(config=config,composition=composition,
        publication=publication,journal_root=journal_root,event_root=event_root,evidence_root=evidence_root,
        verify_live_deployment=verify_live,observe_refresh=observe_refresh,refresh_source=refresh_source,
        select_standing_source=select_standing_source,can_refill=can_refill,request_refill=request_refill)
    require((plan_ready_outbox is None) == (plan_ready_ack_root is None),
            "foo_normal_plan_ready_enrollment")
    plan_ready_bound = False
    custody = bind_native_publication_custody_observer(composition=composition,publication=publication,
        owner_for=lambda issue_id:composition.ordinary_native_broker()._owner("UIF"),
        read_author_original=observe_author_original)
    custody_process = bind_control_systemd_identity(custody_unit)

    restart_ingress = restart_pause = None
    if restart_units is not None:
        from .stokowski_foo_restarted_publish_owner import bind_foo_publish_restart_routes
        require(type(restart_units) is tuple and len(restart_units) == 2
                and restart_units[0] != restart_units[1], "foo_normal_restart_units")
        if probe_unit is not None and plan_ready_ack_root is not None:
            from .stokowski_foo_restart_settlement import RestartPause, bind_restart_settlement_assessment
            assess = bind_restart_settlement_assessment(
                composition=composition, native_uid=config.native_workspace_endpoint.uid,
                observe_native=bind_control_systemd_identity(restart_units[0]),
                fence=publisher.publish_fence, observe_completion=settlement.observe_completion)
            restart_pause = RestartPause(plan_ready_ack_root, assess, evidence_root)
        restart_ingress = bind_foo_publish_restart_routes(
            composition=composition, publication=publication, config=config,
            fence=publisher.publish_fence, native_unit=restart_units[0], installer_unit=restart_units[1],
            restart_pause=restart_pause)
    if held_native is not None:
        from .stokowski_foo_held_transport import HeldNativePort
        require(type(held_native) is HeldNativePort and restart_units is not None and probe_unit is not None,
                "foo_normal_held_native")
        held_native.check_roles(config=config, native_unit=restart_units[0], probe_unit=probe_unit,
                                installer_unit=restart_units[1])
    require((restart_units is None) == (publisher.publish_fence is None),
            "foo_normal_restart_enrollment")
    install_ingress = None
    if install_notice is not None:
        from dataclasses import replace
        from .stokowski_foo_install_notice import (
            bind_install_notice_client, bind_install_notice_owner_reader, bind_install_original_ingress,
        )
        require(restart_ingress is not None and type(install_notice) is tuple and len(install_notice) == 2,
                "foo_normal_install_notice")
        def owner_for(hint):
            return composition.ordinary_native_broker()._owner(hint.project)
        reader = bind_install_notice_owner_reader(composition=composition, publication=publication,
                                                 owner_for=owner_for)
        ports = dict(native_unit=restart_units[0], installer_unit=restart_units[1],
                     read_owner_original=reader)
        install_ingress = bind_install_original_ingress(config=config, owner_for=owner_for, **ports)
        submit = bind_install_notice_client(endpoint=install_notice[0], publisher_enrollment_sha256=install_notice[1],
            native_uid=config.native_workspace_endpoint.uid, timeout=30, **ports)
        settlement = replace(settlement, submit_install_notice=submit)
    if probe_unit is not None:
        from .stokowski_foo_install_attestation import bind_install_attestation_ingress
        from .stokowski_foo_probe_site import bind_probe_status
        require(install_ingress is not None, "foo_normal_install_attestation")
        roles = dict(config=config, native_unit=restart_units[0], probe_unit=probe_unit)
        observe_status = bind_probe_status(**roles, remote=composition.remote)
        attest_install = bind_install_attestation_ingress(**roles, composition=composition,
            publication=publication, installer_unit=restart_units[1])
    root_source_release = None
    if source_owner_unit is not None:
        from .stokowski_foo_normal_source_transport import bind_foo_native_source_release_ingress
        from .stokowski_foo_publication_completion import FooPublicationCompletionJournal
        from .stokowski_foo_refill import bind_publication_release_observer
        from .stokowski_foo_checkout_export import bind_foo_checkout_export
        import asyncio

        journal = FooPublicationCompletionJournal(journal_root)
        async def read_retained(pin):
            return await asyncio.to_thread(journal.read_original, pin)
        observe_release = bind_publication_release_observer(
            remote=composition.remote, repository="maldous/uif", read_retained=read_retained)
        root_source_release = bind_foo_native_source_release_ingress(
            installation_sha256=config.installation_sha256, release_sha256=config.release_sha256,
            observe_source_owner=bind_control_systemd_identity(source_owner_unit),
            observe_release=observe_release,
            export_checkout=bind_foo_checkout_export(
                checkout_uid=config.native_workspace_endpoint.uid, scratch=journal_root,
                observe_released=lambda key: asyncio.run(observe_release(key))))

    def site(*, assembly, stop, composition, observe_publication_completion):
        nonlocal plan_ready_bound
        inputs = get_inputs(assembly=assembly,stop=stop,composition=composition,
            observe_delivery_candidate=observe_delivery_candidate,
            observe_publication_completion=observe_publication_completion,
            custody_evidence=(custody_process,custody),
            selected_normal_workspace=normal_workspace_reference)
        require(inputs.get("normal_workspace") is not None,
                "foo_normal_native_startup_writable_plan")
        if plan_ready_outbox is not None and not plan_ready_bound:
            from .stokowski_foo_plan_ready_binding import bind_foo_enrolled_plan_ready_native
            workspace = inputs["normal_workspace"]
            require(type(workspace) is tuple and len(workspace) == 3 and callable(workspace[2]),
                    "foo_normal_plan_ready_source")
            bind_foo_enrolled_plan_ready_native(composition=composition, config=config,
                observe_source=workspace[2], ports=refill, project="UIF", repository="maldous/uif",
                outbox=plan_ready_outbox, ack_root=plan_ready_ack_root)
            plan_ready_bound = True
        if root_source_release is not None:
            prior_root = inputs['root_publisher_evidence']
            def root_evidence(peer, raw, record, fallback):
                delegated = False
                def next_route(p, r, d):
                    nonlocal delegated
                    delegated = True
                    return _read_route("publisher_evidence", prior_root, p, r, d, fallback)
                return _read_route("source_release", root_source_release, peer, raw, record,
                    next_route, emit_when=lambda: not delegated)
            inputs['root_publisher_evidence'] = root_evidence
        if restart_ingress is not None:
            prior_evidence = inputs["root_publisher_evidence"]
            def with_restart(peer, raw, record, fallback):
                if held_native is not None and _read_route("held_read", held_native.ingress, peer, raw, record) is True:
                    return True
                if probe_unit is not None and (_read_route("probe_status", observe_status, peer, raw, record)
                                               or _read_route("install_attestation", attest_install, peer, raw, record)):
                    return True
                if install_ingress is not None and _read_route("install_original", install_ingress, peer, raw, record):
                    return True
                delegated = False
                def prior_route(*nested):
                    nonlocal delegated
                    delegated = True
                    return prior_evidence(*nested)
                def final_route(*nested):
                    nonlocal delegated
                    delegated = True
                    return fallback(*nested)
                return _read_route("restart_read", restart_ingress, peer, raw, record,
                    prior_route, final_route, emit_when=lambda: not delegated)
            inputs["root_publisher_evidence"] = with_restart
        # The enrolled Author site composes its exact sender and retained
        # attempts around the ordinary workspace ingress, not around a canary.
        return mounted_author_site(assembly=assembly,stop=stop,composition=composition,inputs=inputs)

    return FooNormalStartup(FooDeliveryPorts(reviewers=reviewers,publisher=publisher,
        reviewer_sources=reviewer_sources,refill=refill,publication_only=settlement),select_site(site),
        restart_pause, held_native)


class FooNormalLauncherHooks:
    """One Native process owns the Author, delivery and listener entry points."""

    def __init__(self, *, config, build_author, build_delivery):
        require(type(config) is FooNormalOwnerConfiguration and callable(build_author)
                and callable(build_delivery), "foo_normal_launcher_hooks_binding")
        self._config = config
        self._build_author = build_author
        self._build_delivery = build_delivery
        self._original = None
        self._startup = None

    def build_author_ports(self, *, composition, orchestration, publication):
        from .stokowski_foo_normal_author_startup import FooNormalAuthorStartup
        from .stokowski_foo_author_runtime import FooAuthorRuntimePorts

        require(self._original is None, "foo_normal_launcher_author_already_selected")
        selected = self._build_author(composition=composition, orchestration=orchestration,
                                      publication=publication)
        require(type(selected) is FooNormalAuthorStartup
                and type(selected.author_ports) is FooAuthorRuntimePorts,
                "foo_normal_launcher_author_binding")
        self._original = (composition, orchestration, publication, selected)
        return selected.author_ports

    def build_foo_delivery_ports(self, *, composition, orchestration, publication, release):
        from .stokowski_mixed_routing import MixedRoutingRelease

        require(self._original is not None and self._startup is None
                and all(actual is enrolled for actual, enrolled in zip(
                    (composition, orchestration, publication), self._original[:3]))
                and type(release) is MixedRoutingRelease, "foo_normal_launcher_original")
        selected = self._build_delivery(config=self._config, composition=composition,
            publication=publication, author=self._original[3], release=release)
        require(type(selected) is FooNormalStartup and type(selected.delivery_ports) is FooDeliveryPorts
                and selected.delivery_ports.publication_only is not None
                and selected.delivery_ports.refill is not None
                and callable(selected.native_site), "foo_normal_launcher_delivery_binding")
        if selected.restart_pause is not None:
            selected.restart_pause.install(orchestration.MultiOrchestrator)
        if selected.held_native is not None:
            selected.held_native.install(orchestration.MultiOrchestrator)
        self._startup = selected
        return selected.delivery_ports

    def verify_startup_hooks(self, composition):
        """Read the assembled normal publication/refill binding without effects."""
        from .stokowski_foo_refill import FooReleaseRefill
        from .stokowski_foo_publication_settlement import FooPublicationOnlyPorts
        require(self._startup is not None and composition is self._original[0],
                "foo_normal_launcher_delivery_unmounted")
        ports = self._startup.delivery_ports
        require(type(ports.publisher) is FooGitPublisher
                and callable(ports.publisher.transfer_custody)
                and bool(ports.reviewers or ports.reviewer_sources)
                and type(ports.publication_only) is FooPublicationOnlyPorts
                and ports.publication_only.composition is composition
                and all(callable(fn) for fn in (ports.publication_only.observe_completion,
                    ports.publication_only.attest_completion, ports.publication_only.notify_release))
                and type(ports.refill) is FooReleaseRefill
                and ports.refill.publication_completion is True,
                "foo_normal_launcher_delivery_binding")

    def get_inputs(self, *, assembly, stop, composition):
        require(self._startup is not None and composition is self._original[0],
                "foo_normal_launcher_site_original")
        return self._startup.native_site(assembly=assembly, stop=stop, composition=composition)


def bind_foo_normal_selected_delivery(*, config, composition, publication, author, release,
        publisher, review_configuration, review_configuration_sha256, mounted_author_site,
        deployment_endpoint, deployment_unit, custody_unit, journal_root, event_root, evidence_root,
        observe_refresh, refresh_source, select_standing_source, can_refill, request_refill,
        normal_workspace_reference=None, source_owner_unit=None,
        plan_ready_outbox=None, plan_ready_ack_root=None, restart_units=None, install_notice=None, probe_unit=None,
        held_native=None):
    """Use the very same Author original for Review, custody and candidate readback."""
    from .stokowski_foo_normal_author_startup import FooNormalAuthorStartup
    from .stokowski_foo_normal_review_owner import build_review_sources

    require(type(author) is FooNormalAuthorStartup, "foo_normal_launcher_review_author")
    sources = build_review_sources(release=release, read_author=author.read_author,
        configuration_path=review_configuration, configuration_sha256=review_configuration_sha256)
    require(all(source.enrollment.account_sha256 != author.enrollment.account_sha256
                for source in sources), "foo_normal_launcher_independent_review")
    return bind_foo_normal_native_startup(config=config, composition=composition, publication=publication,
        mounted_author_site=mounted_author_site, observe_author_original=author.read_author_original,
        observe_delivery_candidate=author.observe_delivery_candidate, publisher=publisher,
        reviewer_sources=sources, deployment_endpoint=deployment_endpoint, deployment_unit=deployment_unit,
        custody_unit=custody_unit, journal_root=journal_root, event_root=event_root, evidence_root=evidence_root,
        observe_refresh=observe_refresh, refresh_source=refresh_source,
        select_standing_source=select_standing_source, can_refill=can_refill, request_refill=request_refill,
        normal_workspace_reference=normal_workspace_reference, source_owner_unit=source_owner_unit,
        plan_ready_outbox=plan_ready_outbox, plan_ready_ack_root=plan_ready_ack_root,
        restart_units=restart_units, install_notice=install_notice, probe_unit=probe_unit,
        held_native=held_native)
