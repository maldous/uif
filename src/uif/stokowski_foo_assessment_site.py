"""Commission ordinary assessment in the existing Foo native release configuration."""

from dataclasses import replace
from pathlib import Path
import subprocess

from .openrouter_catalogue import OpenRouterCatalogueReader
from .provider_pool import ProviderRoute
from .stokowski_cloudflare.stock_codex import StockCodexBinding
from .stokowski_mixed_routing import MixedRoutingRelease
from .stokowski_native_stock_assessment import bind_stock_native_assessment
from .stokowski_ordinary_openrouter import exact_free_model
from .stokowski_ordinary_route_owner import OrdinaryRouteOwner


_STOCK_SOCKET = "/run/uif-stokowski-stock-codex/app.sock"
_DEDICATED_SOCKET = "/run/uif-stock-assess/app.sock"
_NATIVE_ROOT = Path("/var/lib/uif-stokowski/native-core-workspaces/uif")


def _stock_main_pid(unit="uif-stokowski-stock-codex.service"):
    """Resolve the stock service for the existing SO_PEERCRED check on each connection."""
    try:
        result = subprocess.run(
            ("/usr/bin/systemctl", "show", unit, "-p", "MainPID", "--value"),
            env={"PATH": "/usr/bin:/bin", "LANG": "C"}, capture_output=True, check=True,
            text=True, timeout=3,
        )
        pid = int(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return pid if pid > 0 else None


def commission_foo_assessment(base, *, stock_route, stock, hosted_routes, catalogue,
                              credential_epoch, assert_isolated, limit_id, max_turn_seconds,
                              assessment_peer_uid=None, assessment_binary_matches=None,
                              prepare_plan_cwd=None):
    """Replace only configured assessment with the protected, enrolled assessment pool.

    Called by the pinned site configuration with the owner's stock account and
    approved route descriptors. Construction does not read credentials or start
    workers. The role readers and reservation functions verify current evidence
    at runtime. Other stages keep their existing enrolled routes and authorities.
    """
    if type(base) is not MixedRoutingRelease or type(base.observe_owner) is not OrdinaryRouteOwner:
        raise ValueError("Expected the enrolled Foo ordinary release")
    owner = base.observe_owner
    if (
        owner.repository != "maldous/uif" or owner.workspace_root != _NATIVE_ROOT
        or type(owner.native_roles) is not frozenset or "assess" not in owner.native_roles
        or any("assess" in route.roles for route in owner.routes)
        or base.stock_assessment is not None or type(stock_route) is not ProviderRoute
        or type(stock) is not StockCodexBinding
        or not (
            (stock.socket_path == _STOCK_SOCKET and assessment_peer_uid is None
                and assessment_binary_matches is None and prepare_plan_cwd is None)
            or (stock.socket_path == _DEDICATED_SOCKET and type(assessment_peer_uid) is int
                and assessment_peer_uid > 0 and assessment_peer_uid != 1000
                and callable(assessment_binary_matches)
                and (prepare_plan_cwd is None or callable(prepare_plan_cwd)))
        )
        or type(hosted_routes) is not tuple or type(catalogue) is not OpenRouterCatalogueReader
        or (base.openrouter_catalogue is not None and base.openrouter_catalogue is not catalogue)
    ):
        raise ValueError("Foo assessment differs from the configured stock release")
    for route in hosted_routes:
        if (
            type(route) is not ProviderRoute or route.roles != frozenset({"assess"})
            or (route.provider, route.client) != ("openrouter", "opencode")
            or not exact_free_model(route.model)
        ):
            raise ValueError("Expected an exact enrolled free hosted assessment route")
    introduced = (stock_route, *hosted_routes)
    for route in introduced:
        if (route.workspace_id, route.project_id, route.repository) != (
            owner.workspace_id, owner.project_id, owner.repository,
        ):
            raise ValueError("Assessment route differs from the Foo project")
    ids = {route.route_id for route in introduced}
    occupied = {route.route_id for route in owner.routes}
    occupied.update(adapter.route.route_id for adapter in base.discovery.adapters)
    occupied.update(route.route_id for route, _ in base.hosted)
    if len(ids) != len(introduced) or ids & occupied:
        raise ValueError("An assessment route ID conflicts with existing enrollment")
    enrolled = replace(owner, routes=(*owner.routes, *introduced), native_roles=owner.native_roles - {"assess"})
    dedicated = assessment_peer_uid is not None
    unit = "uif-stock-assess.service" if dedicated else "uif-stokowski-stock-codex.service"
    port = bind_stock_native_assessment(
        enrolled, route=stock_route, stock=stock, owner_pid=lambda: _stock_main_pid(unit),
        credential_epoch=credential_epoch, assert_isolated=assert_isolated,
        limit_id=limit_id, max_turn_seconds=max_turn_seconds,
        peer_uid=assessment_peer_uid if dedicated else 1000,
        **({"binary_matches": assessment_binary_matches,
            "prepare_plan_cwd": prepare_plan_cwd} if dedicated else {}),
    )
    return replace(base, observe_owner=enrolled, stock_assessment=port, openrouter_catalogue=catalogue)
