"""Finite UID-1000 listener for the one sealed UIF-1349 historical review.

This is not a scheduler or a replacement Native service.  The selected Native
launcher supplies its already-authenticated composition and a stop event; this
module only opens the two currently absent, preprovisioned Native endpoints.
"""

from contextlib import ExitStack
from pathlib import Path
import os
import selectors

from bind_historical_review_bootstrap import bind_one_historical_review_ingresses


_ROOT = Path('/var/lib/uif-stokowski/ordinary-uif1348/historical-review-bootstrap-20261202')
_ASSIGNMENT = Path('/var/lib/uif-stokowski/commissioned-normal/ordinary-assignments-v1/172bcee5-42ec-46ae-9f81-2355a8ac9819.json')
_PATHS = {
    'guard-source': Path('/run/uif-1348-7cf1f8ae/native/guard-source.sock'),
    'review-pool': Path('/run/uif-1348-7cf1f8ae/native/review-pool.sock'),
}


def _absent(path):
    try:
        path.lstat()
    except FileNotFoundError:
        return
    raise RuntimeError('historical bootstrap endpoint already exists')


def load_one_case():
    """Read the root-sealed disk evidence into the reviewer-owned typed value."""
    from uif.stokowski_cloudflare.ordinary_native_source import (
        prepare_historical_native_review_from_disk,
        read_historical_native_review_custody,
        read_historical_ordinary_review_bootstrap,
        read_historical_review_request,
    )

    bootstrap = read_historical_ordinary_review_bootstrap(
        _ROOT / 'native-verified-input.json', _ROOT / 'control-verified-proof.json')
    custody = read_historical_native_review_custody(
        bootstrap=bootstrap, assignment_path=_ASSIGNMENT,
        lease_path=_ROOT / 'native-historical-lease.json')
    request = read_historical_review_request(
        custody=custody, request_path=_ROOT / 'reviewer-verified-intent.json')

    def preparation(candidate):
        from uif.handoff_store import require
        require(candidate == request, 'historical_bootstrap_other_request')
        return prepare_historical_native_review_from_disk(custody=custody, request=request)

    return bootstrap, request, preparation


def serve_historical_native_bootstrap(*, composition, stop):
    """Serve the one case from the real selected UID-1000 composition.

    ``composition`` is deliberately injected by the selected Native launcher;
    this module never rebuilds authority credentials, an owner, or a managed
    Codex binding from disk.  The caller must retain socket lifetime and stop
    control.  Existing socket inodes always refuse rather than being replaced.
    """
    from uif.handoff_store import require
    from uif.stokowski_cloudflare.ordinary_foo_native_host_binding import _config, _material
    from uif.stokowski_cloudflare.ordinary_foo_native_pool import bind_foo_native_pool
    from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
    from uif.stokowski_cloudflare.ordinary_role_listener import open_enrolled_listener

    require(os.getuid() == os.geteuid() == 1000 and callable(stop),
            'historical_bootstrap_native_identity')
    config = _config()
    material, _, _ = _material(config)
    require(material.native_uid == 1000 and set(material.projects) == {'UIF', 'OffMenu'}
            and config.get('review_pool') is not None, 'historical_bootstrap_native_config')
    bootstrap, request, prepare_from_disk = load_one_case()
    require(request.original_id == bootstrap.review_original_id,
            'historical_bootstrap_request')
    # This is the installed Pool/profile/provider configuration, not a copy.
    profile, lookup, settle = bind_foo_native_pool(
        config=config['review_pool'], composition=composition, projects=material.projects)
    pool_prepare = getattr(composition, '_ordinary_pool_review_preparer', None)
    require(callable(pool_prepare), 'historical_bootstrap_pool')

    def result(signal):
        prepared = prepare_from_disk(request)
        require(signal == request.signal and prepared.request == request,
                'historical_bootstrap_result')
        return prepared.current

    handlers = bind_one_historical_review_ingresses(
        bootstrap=bootstrap, read_result=result, prepare_historical=prepare_from_disk,
        pool_prepare=pool_prepare, pool_lookup=lookup, pool_settle=settle,
        native_uid=1000, control_uid=879, reviewer_uid=883,
        release_sha256=material.release_binding_sha256, profile_sha256=profile)
    for path in _PATHS.values():
        _absent(path)
    endpoints = {name: OwnerEndpoint(path, 1000) for name, path in _PATHS.items()}
    with ExitStack() as stack:
        listeners = {
            name: stack.enter_context(open_enrolled_listener(
                endpoint=endpoints[name], group_id=1000, approved_peer_uid=879))
            for name in _PATHS
        }
        with selectors.DefaultSelector() as ready:
            for name, listener in listeners.items():
                ready.register(listener, selectors.EVENT_READ, (name, handlers[name]))
            while not stop():
                for key, _ in ready.select(timeout=0.5):
                    connection, _ = key.fileobj.accept()
                    key.data[1](connection)
