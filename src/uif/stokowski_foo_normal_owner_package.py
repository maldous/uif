"""Project-wide Foo Control and root admission publisher bindings.

Inputs come from selected protected owner configuration. The scheduler
supplies issue locators; these roles never name a successor or infer rights
from issue state. Recovery is a distinct read, not a fresh admission.
"""
from dataclasses import dataclass
import time
from typing import Callable

from .handoff_store import Hold, require
from .stokowski_diagnostics import record_diagnostic
from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from .stokowski_foo_writable_policy import WritableAdmissionLeaves
from .stokowski_writable_native_admission import WritableNativeAuthorAdmission


@dataclass(frozen=True)
class FooControlIntakePorts:
    prepare: Callable
    prepare_batch: Callable
    read_original: Callable
    advance: Callable
    read_continuation: Callable


@dataclass(frozen=True)
class FooAdmissionPublisherPorts:
    publish: Callable
    publish_batch: Callable
    read_leaf: Callable


def _locator(hint):
    require(type(hint) is OrdinaryAdmissionCandidate and hint.project == "UIF",
            "foo_normal_owner_locator")
    return hint


def _admission(hint, result):
    require(type(result) is WritableNativeAuthorAdmission
            and (result.project, result.assignment.scope.key.issue_id, result.assignment.scope_sha256)
            == (hint.project, hint.issue_id, hint.scope_sha256), "foo_normal_owner_admission")
    return result


def _batch(select, action, hints, *, role, stage):
    """Preserve batch results while making bounded refusal state observable."""
    started = time.monotonic()
    def diagnostic(hint, outcome, reason):
        try:
            # The protected scope pin correlates one existing row without
            # exposing its issue, candidate, workspace, or callback payload.
            record_diagnostic(role, stage, outcome, reason, started, operation=hint.scope_sha256)
        except Exception:
            pass

    def held_reason(error):
        # A Hold does not authorize inspection of the callback's data. Map
        # only stable, existing codes; unknown holds retain the prior meaning.
        if error.args == ("invalid_json",):
            return "invalid_json"
        if error.args == ("ordinary_owner_transport_timeout",):
            return "ordinary_owner_transport_timeout"
        return "batch_action_held"

    selection = select(hints)
    allowed = frozenset(selection.ready)
    results = []
    for hint in hints:
        if hint not in allowed:
            diagnostic(hint, "hold", "batch_candidate_not_ready")
            results.append(None)
            continue
        try:
            results.append(action(hint))
        except Hold as error:
            # None here is only a held batch row, never proof of original
            # absence. Independently eligible peers remain runnable.
            diagnostic(hint, "hold", held_reason(error))
            results.append(None)
        except OSError:
            diagnostic(hint, "unavailable", "batch_action_unavailable")
            results.append(None)
    return tuple(results)


def bind_foo_normal_control_package(*, site, material, observe_issue, normal_context):
    """Bind distinct mutation and original-read callbacks in enrolled Control."""
    require(callable(observe_issue) and type(normal_context) is dict
            and callable(normal_context.get("read_retained_plan"))
            and callable(normal_context.get("pin_retained_plan"))
            and callable(normal_context.get("observe_retained_source")),
            "foo_normal_control_package_binding")
    fresh = site["control"](material=material, observe_issue=observe_issue, normal_delivery=True)
    observe = site["control"](material=material, observe_issue=observe_issue,
                             observe_only=True, normal_delivery=True)
    continuation = site["normal_control"](material=material, **normal_context)

    def prepare(hint):
        return _admission(_locator(hint), fresh(hint))

    def read_original(hint, plan):
        # This reads the grant just prepared for publication; historical
        # continuation uses the separately retained plan readers below.
        return _admission(_locator(hint), observe(hint, reviewed=plan))

    return FooControlIntakePorts(prepare, lambda hints: _batch(site["select_fresh_candidates"], prepare, hints,
                                 role="control", stage="intake"),
                                read_original, continuation, continuation.read_original)


def bind_foo_normal_admission_publisher(*, site, admission_root, native_uid, read_control_original,
                                       observe_native_placement):
    """Use authenticated Control original and Native placement at the writer."""
    leaves = site["publisher"](root=admission_root, native_uid=native_uid,
                               read_control_original=read_control_original,
                               observe_native_placement=observe_native_placement)
    require(type(leaves) is WritableAdmissionLeaves, "foo_normal_publisher_binding")

    def publish(hint):
        return _admission(_locator(hint), leaves.publish(hint))

    return FooAdmissionPublisherPorts(publish, lambda hints: _batch(site["select_fresh_candidates"], publish, hints,
                                      role="publisher", stage="admission"),
                                      leaves.read)


def bind_foo_normal_control_publisher_ingress(*, site, control, material):
    """Export the exact original lookup for use in Control's completion listener."""
    from .stokowski_cloudflare.ordinary_foo_control_site import FooControlMaterial
    from .stokowski_foo_admission_publication_transport import bind_control_publication_read

    require(type(control) is FooControlIntakePorts and type(material) is FooControlMaterial,
            "foo_normal_control_publication_binding")
    return bind_control_publication_read(control_uid=material.control_uid,
        release_sha256=material.release_binding_sha256, read_approved_plan=site["read_writable_plan"],
        read_original=control.read_original)


def bind_foo_normal_publisher_from_control(*, site, admission_root, native_uid, control_endpoint,
        release_sha256, observe_control_process, observe_native_placement):
    """Connect the root publisher to the enrolled Control peer, not a local callback."""
    from .stokowski_foo_admission_publication_transport import bind_foo_publication_control_client

    read_original = bind_foo_publication_control_client(endpoint=control_endpoint,
        release_sha256=release_sha256, observe_control_process=observe_control_process)
    return bind_foo_normal_admission_publisher(site=site, admission_root=admission_root,
        native_uid=native_uid, read_control_original=read_original,
        observe_native_placement=observe_native_placement)
