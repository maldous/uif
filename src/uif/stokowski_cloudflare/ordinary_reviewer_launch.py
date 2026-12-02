"""Candidate-bound runtime composition for the enrolled independent reviewer.

The reviewer listener has three deliberately separate inputs.  Native sends a
completion notice, the guarded evaluator sends an explicit authored decision,
and Control reads the retained verdict.  This module joins those existing
typed adapters into the installed reviewer role without treating an exit,
terminal transport acknowledgement, or profile registration as a decision.
"""

import socket

from ..effect_authority import pinned_sha
from ..handoff_store import require, wire
from .native_composition import _retain_handoff_original
from .ordinary_completion_recovery import bind_reviewer_completion_recovery
from .ordinary_evaluator_receipts import bind_guarded_evaluator_receipts
from .ordinary_guarded_evaluator import (
    bind_guarded_evaluator,
    read_registered_guarded_profile,
    verify_registered_guarded_runner,
)
from .ordinary_owner_runtime import bind_independent_review_ingress
from .ordinary_review_read_transport import bind_reviewer_verdict_read_ingress
from .ordinary_review_worker import FirstGuardedRecoveryBinding, bind_ordinary_review_worker
from .ordinary_reviewer_decision import bind_same_role_no_write_evaluator
from .ordinary_role_assembly import EnrolledAssembly
from .ordinary_review_journal import ReviewCustody


_PORTS = frozenset({"review", "terminal-receipt", "verdict-read"})


def build_reviewer_role_ports(*, assembly, release_binding_sha256,
                              installation_sha256, custody, profile_sha256,
                              control_uid, projects, read_native,
                              resolve_launch, read_projection,
                              install_decision_callback, host_runner,
                              prepare_guarded,
                              resolve_current, stop, resource_check, recover_guarded=None,
                              validate_prepared_scope=None, first_guarded_recovery=None,
                              on_retained_verdict=None, observe_reserved_prefork=None,
                              resume_reserved_prefork=None):
    """Return the three served reviewer ports and its bounded recovery tick.

    Every callable is supplied by the enrolled role wrapper.  The protected
    assembly fixes peer paths and identities, while this composition fixes the
    source adapter.  Neither the manifest nor a socket client chooses a
    runner, profile, decision, or authority input.
    """
    release = pinned_sha(release_binding_sha256)
    installation = pinned_sha(installation_sha256)
    require(type(assembly) is EnrolledAssembly
            and assembly.role == "reviewer"
            and assembly.uid == custody.reviewer_uid
            and assembly.release_sha256 == release
            and assembly.installation_sha256 == installation
            and set(name for name, _ in assembly.endpoints) == _PORTS
            and type(custody) is ReviewCustody
            and custody.native_uid != custody.reviewer_uid
            and type(control_uid) is int
            and control_uid not in (custody.native_uid, custody.reviewer_uid)
            and dict(assembly.peer_uids) == {
                "review": custody.native_uid,
                "terminal-receipt": custody.reviewer_uid,
                "verdict-read": control_uid,
            }
            and all(callable(adapter) for adapter in (
                read_native, resolve_launch, read_projection,
                install_decision_callback,
                prepare_guarded, resolve_current,
                stop, resource_check,
            )), "ordinary_reviewer_launch_binding")

    endpoints = dict(assembly.endpoints)
    require(recover_guarded is None or callable(recover_guarded), 'ordinary_reviewer_launch_binding')
    require(on_retained_verdict is None or callable(on_retained_verdict),
            'ordinary_reviewer_launch_retained_hook')
    require(first_guarded_recovery is None or type(first_guarded_recovery) is FirstGuardedRecoveryBinding,
            'ordinary_reviewer_launch_first_guarded_binding')
    require((observe_reserved_prefork is None and resume_reserved_prefork is None)
            or (first_guarded_recovery is None and callable(observe_reserved_prefork)
                and callable(resume_reserved_prefork)), 'ordinary_reviewer_launch_resume_binding')

    def open_terminal_connection():
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            connection.connect(str(endpoints["terminal-receipt"].path))
        except BaseException:
            connection.close()
            raise
        return connection

    # Verify the registered no-write profile and the installed runner before
    # exposing its decision callback.  This is only identity readback; it is
    # neither an evaluation nor a terminal result.
    profile = read_registered_guarded_profile(custody, profile_sha256)
    verify_registered_guarded_runner(custody, profile_sha256,
                                     host_runner=host_runner)

    # This inlet retains only an authenticated terminal packet from the exact
    # enrolled evaluator peer.  It is deliberately created before the runner
    # callback is installed so the callback can never point at a log/exit
    # observer or an unbound transport.
    terminal_ingress, terminal_observe = bind_guarded_evaluator_receipts(
        custody=custody, profile_sha256=profile_sha256,
        binding_sha256=release, evaluator_uid=custody.reviewer_uid,
        resolve_reserved=lambda request: resolve_reserved(request),
    )

    # The same-role finalizer owns the reservation and verifies a decision
    # written by the enrolled guard callback.  Its terminal publication goes
    # only to the separately served authenticated inlet above.
    reserve, resolve_reserved, author, publish = bind_same_role_no_write_evaluator(
        custody=custody, profile_sha256=profile_sha256,
        binding_sha256=release, control_uid=control_uid,
        resolve_launch=resolve_launch, read_projection=read_projection,
        open_reviewer_connection=open_terminal_connection,
        observe_reviewer_receipt=terminal_observe,
    )
    # The fixed site adapter is the only producer allowed to hand `author` to
    # the runner's explicit decision callback.  It must read back that exact
    # object after registration: a no-op or a different closure cannot use
    # stdout, an exit status, or the terminal acknowledgement as a substitute.
    require(install_decision_callback(author) is author,
            "ordinary_reviewer_launch_decision_callback")
    run_guarded, _observe_guarded = bind_guarded_evaluator(
        custody=custody, profile=profile, host_runner=host_runner,
        prepare_guarded=prepare_guarded, observe_guarded=terminal_observe,
        stop=stop, resource_check=resource_check, validate_prepared_scope=validate_prepared_scope,
    )

    def submit(request, current):
        """Reserve before invoking the guard and publish only a real verdict."""
        reservation, created = reserve(request)
        require(reservation.request == request,
                "ordinary_reviewer_launch_reservation")
        if created:
            # The guarded adapter validates the protected preparation and
            # runner provenance.  Its return is deliberately ignored because
            # only `publish` joins the authenticated terminal and decision.
            run_guarded(request, current)
        return publish(request)

    def observe(request):
        # Same-original finalization only.  It never starts another guarded
        # run. Recovery may consume a retained typed event, never start one.
        recovered = None
        if recover_guarded is not None:
            recovered = recover_guarded(request)
        # A sealed first-launch recovery may proceed only after its owner port
        # proves this exact retained intent never entered guard custody. Do not
        # let ordinary publication resolve/prep a pool launch while that proof
        # is pending or absent; a retained guarded outcome still finalizes.
        if (first_guarded_recovery is not None
                and first_guarded_recovery.original_id == request.original_id
                and recovered is None):
            return None
        return publish(request)

    def resume_reserved(request, intent_sha256):
        reservation = resolve_reserved(request.original_id)
        if reservation is None or stop() or resource_check() is False:
            return
        require(reservation.request == request, 'ordinary_reviewer_launch_reservation')
        if observe_reserved_prefork(request) is not True:
            return
        original = wire({'schema': 'uif.ordinary-review-prefork-resume/1',
                         'original_id': request.original_id, 'run_id': reservation.evaluator_run_id,
                         'intent_sha256': pinned_sha(intent_sha256)})
        retained = _retain_handoff_original(custody.directory,
            request.original_id + '.guarded-prefork-resume', original, 8192)
        if retained.created:
            resume_reserved_prefork(request)

    review = bind_ordinary_review_worker(
        custody=custody, evaluator_profile_sha256=profile.fingerprint(),
        resolve_current=resolve_current, submit_evaluation=submit,
        observe_evaluation=observe, first_guarded_recovery=first_guarded_recovery,
        on_retained_verdict=on_retained_verdict,
        resume_reserved_evaluation=resume_reserved if resume_reserved_prefork is not None else None,
    )
    native_review = bind_independent_review_ingress(
        release_binding_sha256=release, native_uid=custody.native_uid,
        custody=custody, review=review,
    )
    verdict_read = bind_reviewer_verdict_read_ingress(
        custody=custody, control_uid=control_uid, release_sha256=release,
    )
    recovery = bind_reviewer_completion_recovery(
        custody=custody, projects=projects, read_native=read_native,
        review=review,
    )
    return {
        "review": native_review,
        "terminal-receipt": terminal_ingress,
        "verdict-read": verdict_read,
    }, recovery
