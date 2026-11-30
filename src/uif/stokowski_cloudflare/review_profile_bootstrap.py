"""Register or verify one pinned no-write profile under its enrolled reviewer."""

import argparse
import json
from pathlib import Path

from ..effect_authority import AuthorityIdentity, pinned_sha
from ..handoff_store import Hold, digest, require, wire
from .ordinary_guarded_evaluator import read_registered_guarded_profile, register_guarded_profile
from .ordinary_review_journal import ReviewCustody
from .remote_authority import protected_record

_SCHEMA = 'uif.review-profile-bootstrap/1'
_MODES = ('register', 'verify')


def _absolute(value):
    require(type(value) is str, 'review_profile_bootstrap_path')
    path = Path(value)
    require(path != Path('/') and path.is_absolute() and str(path) == value
            and '..' not in path.parts, 'review_profile_bootstrap_path')
    return path


def invoke(mode, *, config_path, config_sha256):
    """Use a protected owner envelope and an independently held digest."""
    require(mode in _MODES, 'review_profile_bootstrap_mode')
    cfg = protected_record(_absolute(config_path))
    require(type(cfg) is dict and cfg.keys() == {
        'schema', 'reviewer', 'reviewer_uid', 'native_uid', 'directory',
        'profile', 'profile_sha256',
    } and cfg['schema'] == _SCHEMA and digest(cfg) == pinned_sha(config_sha256),
            'review_profile_bootstrap_config_changed')
    try:
        reviewer = AuthorityIdentity(**cfg['reviewer'])
    except (TypeError, ValueError):
        raise Hold('review_profile_bootstrap_reviewer') from None
    custody = ReviewCustody(_absolute(cfg['directory']), reviewer,
                           cfg['reviewer_uid'], cfg['native_uid'])
    profile_pin = pinned_sha(cfg['profile_sha256'])
    require(type(cfg['profile']) is dict and digest(cfg['profile']) == profile_pin,
            'review_profile_bootstrap_profile_changed')
    if mode == 'register':
        return register_guarded_profile(custody, wire(cfg['profile']),
                                        expected_sha256=profile_pin)
    verified = read_registered_guarded_profile(custody, profile_pin)
    return {'profile_sha256': verified.fingerprint(), 'status': 'verified_not_evaluated'}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=_MODES)
    parser.add_argument('--config', required=True)
    parser.add_argument('--config-sha256', required=True)
    args = parser.parse_args(argv)
    try:
        result = invoke(args.mode, config_path=args.config, config_sha256=args.config_sha256)
    except (Hold, OSError):
        parser.exit(1, 'Reviewer profile bootstrap held; reconcile the protected original.\n')
    print(json.dumps(result, sort_keys=True))


if __name__ == '__main__':
    main()
