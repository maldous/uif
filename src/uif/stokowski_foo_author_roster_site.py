"""Compose protected Foo Author senders into a single Native owner site."""

from dataclasses import dataclass
from typing import Callable

from .provider_pool import ProviderRoute
from .quota_handoff import SHA
from .stokowski_dynamic_roster import ProviderEnrollment
from .stokowski_foo_author_runtime import build_enrolled_foo_author_ports
from .stokowski_mixed_routing import MixedRoutingRelease
from .stokowski_ordinary_route_owner import OrdinaryRouteOwner
from .stokowski_writable_native_admission import WritableNativeAuthorAdmission


@dataclass(frozen=True)
class FooAuthorSenderPorts:
    """Readbacks supplied by an already-enrolled protected Author owner.

    The finalizer joins the enrolled sender to the normal release. The terminal
    reader identifies the exact route of that retained original, including
    when a formerly eligible model disappears from today's catalogue.
    """

    enrollment: ProviderEnrollment
    prepare_release: Callable
    read_terminal_route: Callable


def compose_foo_author_sender_ports(senders):
    """Compose release updates and settle only an unambiguous exact route."""
    if type(senders) is not tuple or not senders:
        raise ValueError("Expected protected Foo Author senders")
    for item in senders:
        if (type(item) is not FooAuthorSenderPorts
                or type(item.enrollment) is not ProviderEnrollment
                or item.enrollment.repository != "maldous/uif"
                or type(item.enrollment.roles) is not frozenset
                or item.enrollment.roles != frozenset({"author"})
                or not all(type(value) is str and SHA.fullmatch(value) for value in (
                    item.enrollment.account_sha256, item.enrollment.client_build_sha256,
                    item.enrollment.credential_epoch_sha256,
                ))
                or not callable(item.prepare_release) or not callable(item.read_terminal_route)):
            raise ValueError("Expected an exact protected Foo Author enrollment")
    if len({item.enrollment for item in senders}) != len(senders):
        raise ValueError("Duplicate Foo Author sender enrollment")

    def prepare(base, publication):
        if type(base) is not MixedRoutingRelease or type(base.observe_owner) is not OrdinaryRouteOwner:
            raise ValueError("Foo Author senders require the existing Native owner")
        owner = base.observe_owner
        scope = (owner.workspace_id, owner.project_id, owner.repository)
        if any((item.enrollment.workspace_id, item.enrollment.project_id, item.enrollment.repository)
               != scope for item in senders):
            raise ValueError("Foo Author sender differs from the existing Native owner")
        for item in senders:
            base = item.prepare_release(base, publication)
            if type(base) is not MixedRoutingRelease:
                raise ValueError("Foo Author sender did not return a mixed release")
        return base

    def resolve(admission, receipt):
        if type(admission) is not WritableNativeAuthorAdmission or type(receipt) is not dict:
            return None
        metadata = tuple(receipt.get(k) for k in ("route_id", "client", "model", "role"))
        if not all(type(value) is str and value for value in metadata) or metadata[-1] != "author":
            return None
        grant = admission.assignment
        scope = (grant.scope.key.workspace_id, grant.scope.key.project_id, grant.source.repository)
        candidates = []
        for item in senders:
            enrolled = item.enrollment
            if ((enrolled.workspace_id, enrolled.project_id, enrolled.repository) != scope
                    or enrolled.client != metadata[1]):
                continue
            route = item.read_terminal_route(admission, receipt)
            if route is None:
                continue
            if (type(route) is not ProviderRoute or not enrolled.permits(route)
                    or route.roles != frozenset({"author"})
                    or (route.route_id, route.client, route.model, "author") != metadata):
                return None
            candidates.append(route)
        return candidates[0] if len(candidates) == 1 else None

    return prepare, resolve


def build_enrolled_foo_author_roster_ports(*, composition, installation_sha256, release_sha256,
                                           read_control_decision, observe_workspace, senders,
                                           prepared_author=None, continue_dispatch=None, normal_delivery_ready=None, normal_delivery_restore=None, read_retained_control_decision=None, read_reclaimed_admission=None, observe_retained_workspace=None):
    prepare, resolve = compose_foo_author_sender_ports(senders)
    return build_enrolled_foo_author_ports(
        composition=composition, installation_sha256=installation_sha256, release_sha256=release_sha256,
        read_control_decision=read_control_decision, observe_workspace=observe_workspace,
        resolve_terminal_route=resolve, prepare_release=prepare,
        **({"prepared_author": prepared_author} if prepared_author is not None else {}),
        **({"continue_dispatch": continue_dispatch} if continue_dispatch is not None else {}),
        **({"normal_delivery_ready": normal_delivery_ready} if normal_delivery_ready is not None else {}),
        **({"normal_delivery_restore": normal_delivery_restore} if normal_delivery_restore is not None else {}),
        **({"read_retained_control_decision": read_retained_control_decision} if read_retained_control_decision is not None else {}),
        **({"read_reclaimed_admission": read_reclaimed_admission} if read_reclaimed_admission is not None else {}),
        **({"observe_retained_workspace": observe_retained_workspace} if observe_retained_workspace is not None else {}),
    )
