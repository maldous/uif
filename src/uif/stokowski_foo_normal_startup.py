"""Compose the normal Native startup from its enrolled owner ports."""
from dataclasses import dataclass
from pathlib import Path

from .handoff_store import require
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from .stokowski_foo_admission_publication_transport import bind_control_systemd_identity
from .stokowski_foo_delivery_site import (
    FooDeliveryPorts, FooDynamicReviewer, FooGitPublisher, FooIndependentReviewer,
)
from .stokowski_foo_normal_owner_configuration import FooNormalOwnerConfiguration
from .stokowski_foo_production_readbacks import bind_bounded_foo_deployment_verifier
from .stokowski_foo_publication_owner_site import bind_foo_publication_runtime


@dataclass(frozen=True)
class FooNormalStartup:
    delivery_ports: FooDeliveryPorts
    native_site: object


def bind_foo_normal_native_startup(*, config, composition, publication, mounted_author_site,
        observe_author_original, observe_delivery_candidate, publisher, reviewers=(), reviewer_sources=(),
        deployment_endpoint, deployment_unit, custody_unit, journal_root, event_root, evidence_root,
        observe_refresh, refresh_source, select_standing_source, can_refill, request_refill):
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
    from .stokowski_foo_normal_git_custody_evidence import bind_native_publication_custody_observer

    verify_live = bind_bounded_foo_deployment_verifier(endpoint=deployment_endpoint,
                                                       observe_owner=bind_control_systemd_identity(deployment_unit))
    settlement, refill, select_site = bind_foo_publication_runtime(config=config,composition=composition,
        publication=publication,journal_root=journal_root,event_root=event_root,evidence_root=evidence_root,
        verify_live_deployment=verify_live,observe_refresh=observe_refresh,refresh_source=refresh_source,
        select_standing_source=select_standing_source,can_refill=can_refill,request_refill=request_refill)
    custody = bind_native_publication_custody_observer(composition=composition,publication=publication,
        owner_for=lambda issue_id:composition.ordinary_native_broker()._owner("UIF"),
        read_author_original=observe_author_original)
    custody_process = bind_control_systemd_identity(custody_unit)

    def site(*, assembly, stop, composition, observe_publication_completion):
        inputs = get_inputs(assembly=assembly,stop=stop,composition=composition,
            observe_delivery_candidate=observe_delivery_candidate,
            observe_publication_completion=observe_publication_completion,
            custody_evidence=(custody_process,custody))
        require(inputs.get("normal_workspace") is not None,
                "foo_normal_native_startup_writable_plan")
        # The enrolled Author site composes its exact sender and retained
        # attempts around the ordinary workspace ingress, not around a canary.
        return mounted_author_site(assembly=assembly,stop=stop,composition=composition,inputs=inputs)

    return FooNormalStartup(FooDeliveryPorts(reviewers=reviewers,publisher=publisher,
        reviewer_sources=reviewer_sources,refill=refill,publication_only=settlement),select_site(site))
