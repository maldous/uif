"""Bind one sealed historical-review case to existing Foo role transports.

This is deliberately an in-process Native adapter.  It neither opens a
listener, starts a role, nor constructs an owner/claim from disk.  The caller
must already be the enrolled UID-1000 Native role and supply the authenticated
historical result reader plus the real ``OrdinaryPoolReviewOwner`` loaded from
the selected Native configuration.
"""

def bind_one_historical_review(*, bootstrap, read_result, prepare_historical,
                               pool_prepare, pool_lookup, pool_settle,
                               native_uid, control_uid, reviewer_uid,
                               release_sha256, profile_sha256):
    """Return the exact existing Native handlers for one historical original.

    ``prepare_historical`` is the Native verifier's in-process callback.  It
    returns a ``NativeReviewPreparation`` only after it has re-read the sealed
    author result and Control's historical no-write proof.  The adapter makes
    that callback unreachable for every other signal or review original.
    """
    from uif.handoff_store import require
    from uif.stokowski_cloudflare.native_composition import OrdinaryCompletionSignal
    from uif.stokowski_cloudflare.ordinary_completion_recovery import CompletionRecoveryPage
    from uif.stokowski_cloudflare.ordinary_native_source import (
        HistoricalOrdinaryReviewBootstrap,
        NativeReviewPreparation,
    )
    from uif.stokowski_cloudflare.ordinary_review_evidence import ProtectedOrdinaryResult
    from uif.stokowski_cloudflare.ordinary_review_worker import ReviewEvaluationRequest

    require(type(bootstrap) is HistoricalOrdinaryReviewBootstrap
            and callable(read_result) and callable(prepare_historical)
            and all(callable(item) for item in (pool_prepare, pool_lookup, pool_settle))
            and (native_uid, control_uid, reviewer_uid) == (1000, 879, 883),
            'historical_review_bootstrap_binding')
    signal = bootstrap.proof.signal
    require(type(signal) is OrdinaryCompletionSignal, 'historical_review_bootstrap_signal')

    def exact_result(candidate):
        require(candidate == signal, 'historical_review_bootstrap_other_signal')
        current = read_result(candidate)
        require(type(current) is ProtectedOrdinaryResult and current.retained_signal == signal
                and current.native_original_id == bootstrap.native_original_id,
                'historical_review_bootstrap_result')
        return current

    def prepare(request):
        require(type(request) is ReviewEvaluationRequest
                and request.signal == signal
                and request.original_id == bootstrap.review_original_id,
                'historical_review_bootstrap_other_original')
        preparation = prepare_historical(request)
        require(type(preparation) is NativeReviewPreparation
                and preparation.request == request
                and preparation.signal == signal
                and preparation.current == exact_result(signal),
                'historical_review_bootstrap_preparation')
        return pool_prepare(preparation)

    def lookup(request):
        require(type(request) is ReviewEvaluationRequest
                and request.signal == signal
                and request.original_id == bootstrap.review_original_id,
                'historical_review_bootstrap_other_original')
        return pool_lookup(request)

    def settle(request, terminal):
        require(type(request) is ReviewEvaluationRequest
                and request.signal == signal
                and request.original_id == bootstrap.review_original_id,
                'historical_review_bootstrap_other_original')
        return pool_settle(request, terminal)

    def page(limit, cursor):
        require(type(limit) is int and 1 <= limit <= 4 and cursor is None,
                'historical_review_bootstrap_page')
        # This is a bounded recovery read of the one sealed signal, not a queue
        # refill.  The result reader still independently checks the same seal.
        exact_result(signal)
        return CompletionRecoveryPage((signal,), None, 0)

    return {
        'read_result': exact_result,
        'read_page': page,
        'prepare': prepare,
        'lookup': lookup,
        'settle': settle,
        'native_uid': native_uid,
        'control_uid': control_uid,
        'reviewer_uid': reviewer_uid,
        'release_sha256': release_sha256,
        'profile_sha256': profile_sha256,
    }


def bind_one_historical_review_ingresses(**inputs):
    """Compose authenticated socket handlers; the caller owns socket lifetime.

    The returned callables are passed only to the normal enrolled Native role
    listener.  This helper does not unlink, bind, or replace any live socket.
    """
    from uif.stokowski_cloudflare.ordinary_completion_recovery_transport import (
        bind_native_completion_page_ingress,
        bind_native_completion_result_ingress,
    )
    from uif.stokowski_cloudflare.ordinary_pool_review_transport import (
        bind_native_pool_review_ingress,
    )

    bound = bind_one_historical_review(**inputs)
    common = dict(native_uid=bound['native_uid'], release_sha256=bound['release_sha256'])
    return {
        # Controller 879 gets only an exact-result read plus the Pool bridge.
        'guard-source': bind_native_completion_result_ingress(
            owner_uid=bound['control_uid'], read_result=bound['read_result'], **common),
        'review-pool': bind_native_pool_review_ingress(
            controller_uid=bound['control_uid'], profile_sha256=bound['profile_sha256'],
            prepare=bound['prepare'], lookup=bound['lookup'], settle=bound['settle'], **common),
        # Existing Control/Reviewer recovery readers may inspect the one signal,
        # but can obtain its result only through their enrolled UID inlet.
        'control-read': bind_native_completion_page_ingress(
            owner_uid=bound['control_uid'], read_native=bound['read_page'],
            read_result=bound['read_result'], **common),
        'review-read': bind_native_completion_page_ingress(
            owner_uid=bound['reviewer_uid'], read_native=bound['read_page'],
            read_result=bound['read_result'], **common),
    }
