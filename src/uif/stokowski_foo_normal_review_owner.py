"""Existing enrolled Review recipient; no credentials, model sends or scheduler at load."""
from pathlib import Path
import time
from uif.provider_pool import ProviderRoute
from uif.stokowski_cloudflare.remote_authority import protected_record
from uif.stokowski_ordinary_hosted_review_site import review_bindings
from uif.stokowski_ordinary_hosted_ports import ordinary_openrouter_adapter, bind_ordinary_stock_reviewer_port
from uif.stokowski_trial_hosted_site import ordinary_endpoint
from uif.stokowski_trial_hosted_transport import bind_hosted_account_reader, bind_hosted_trial_sender
from uif.stokowski_dynamic_roster import ProviderEnrollment, QualifiedModel
from uif.stokowski_foo_delivery_site import FooDynamicReviewer
from uif.stokowski_diagnostics import record_diagnostic

_QUALIFIED = ()
_ADAPTERS = {}
_RETAINED_PORTS = {}


def _review_diagnostic(stage, outcome, reason, started):
    """Bounded Review state that never changes a qualification decision."""
    try:
        record_diagnostic("review", stage, outcome, reason, started)
    except Exception:
        pass


def build_review_sources(*, release, read_author, configuration_path, configuration_sha256):
    """Use the existing roster refresh and protected per-offer account reader.

    read_author is supplied by the independently pinned Stock Author owner and
    must resolve the exact retained StockNativeAuthorPort for native custody.
    This module never guesses author lineage from the current offered model.
    """
    if not callable(read_author) or not isinstance(configuration_path, Path) or not configuration_path.is_absolute():
        raise ValueError('Retained Stock Author owner resolver unavailable')
    global _ADAPTERS, _RETAINED_PORTS
    bindings = review_bindings(protected_record(configuration_path), configuration_sha256)
    endpoint = ordinary_endpoint('review')
    adapters = {}
    enrolled = {b.route: b for b in bindings}
    for binding in bindings:
        route = binding.route
        port = bind_ordinary_stock_reviewer_port(route, enrollment=binding, max_prompt_bytes=65536)
        _RETAINED_PORTS[route] = port
        async def account(offer, binding=binding):
            return await bind_hosted_account_reader(endpoint, offer=offer, enrollment=binding)()
        adapters[route] = ordinary_openrouter_adapter(route,
            catalogue=lambda: (release.openrouter_catalogue._snapshot(release.discovery.clock())
                if release.openrouter_catalogue is not None else {}),
            account=account, clock=release.discovery.clock, reviewer_port=port)
    _ADAPTERS = adapters
    async def qualified():
        global _QUALIFIED
        _QUALIFIED = ()
        rows = []
        for route, adapter in adapters.items():
            started = time.monotonic()
            evidence = await adapter.read()
            if evidence is None:
                continue
            offer, row = evidence
            expiry = min(offer.expires_at, row.get('expires_at', 0))
            if release.discovery.clock() < expiry:
                rows.append(QualifiedModel(route, evidence, expiry))
            else:
                _review_diagnostic("eligibility", "hold", "review_qualification_expired", started)
        _QUALIFIED = tuple(rows)
        return _QUALIFIED
    def project(evidence, request):
        started = time.monotonic()
        offer, row = evidence
        matches = [a for r,a in adapters.items() if enrolled[r].current_for('review',offer,0)]
        if len(matches) != 1:
            _review_diagnostic("lineage", "hold", "review_lineage_unresolved", started)
            return None
        return matches[0].project(evidence, request)
    async def sender(stage, choice):
        started = time.monotonic()
        binding = enrolled.get(choice.route)
        if binding is None:
            _review_diagnostic("lineage", "hold", "review_sender_unenrolled", started)
            return None
        return bind_hosted_trial_sender(endpoint, choice.route, 'review',
            ordinary_offer=choice.observation.openrouter_offer, enrollment=binding)
    route = bindings[0].route
    enrollment = ProviderEnrollment(**{name:getattr(route,name) for name in (
        'provider','client','client_build_sha256','account_sha256','credential_epoch_sha256',
        'workspace_id','project_id','repository','roles')})
    return (FooDynamicReviewer(enrollment, qualified, project, sender, read_author,
        read_hosted_reviewer=lambda stage,choice:_RETAINED_PORTS.get(choice.route)),)


def review_is_ready(*, author_enrollment):
    import time
    now=time.time()
    for qualified in _QUALIFIED:
        route=qualified.route
        adapter=_ADAPTERS.get(route)
        observed=adapter.project(qualified.evidence,None) if adapter is not None else None
        if (now<qualified.expires_at and observed is not None
                and observed.classification=='available' and observed.can_reserve is True
                and route.account_sha256!=author_enrollment.account_sha256):
            return True
    return False


def read_reviewers():
    """Return only actual source-pinned enrollment ports, including withdrawn offers.

    Catalogue withdrawal does not erase the original recipient's custody.
    This accessor performs no discovery refresh, provider turn or new enrollment.
    """
    return tuple(_RETAINED_PORTS.values())
