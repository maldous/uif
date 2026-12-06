"""Fixed UID 883 launcher for the current Foo guarded full-report reviewer.

The protected release owner supplies the current guard endpoint and release
pin, plus the quota-account fingerprint from the enrolled Native review route.
Custody and read-only runner provenance come from the already enrolled,
independently pinned Foo reviewer sources.
"""

import asyncio
from dataclasses import dataclass
import os
from pathlib import Path
import sys

from ..effect_authority import AuthorityIdentity, pinned_sha
from ..handoff_store import Hold, digest, require
from ..stokowski_native_guarded_review_transport import REVIEW_SOCKET, run_foo_current_guarded_review
from .ordinary_owner_transport import OwnerEndpoint
from .ordinary_review_journal import ReviewCustody
from .remote_authority import protected_record

_CONFIG = Path('/etc/uif-stokowski/current-reviewer.json')
_CONFIG_PIN_ENV = 'UIF_CURRENT_REVIEWER_CONFIG_SHA256'
_ENROLLED_SOURCE = Path('/etc/uif/ordinary-uif1348/reviewer.json')
_PROFILE_SOURCE = Path('/etc/uif/ordinary-uif1348/review-profile-bootstrap.json')
_LEGACY_ROOTS = (Path('/run/uif-1348-7cf1f8ae'), Path('/run/uif-1353-review-recovery'),
                 Path('/run/uif1374-hosted-readonly'))
_REVIEWER_UID = 883
_GUARD_UID = 879
_NATIVE_UID = 1000


@dataclass(frozen=True)
class _ReadOnlyRunnerProvenance:
    record: dict

    def provenance(self, mode):
        require(mode == 'read-only', 'current_reviewer_runner_mode')
        return self.record


def _path(value):
    require(type(value) is str and value != '/' and Path(value).is_absolute()
            and str(Path(value)) == value and '..' not in Path(value).parts, 'current_reviewer_path')
    return Path(value)


def _guard_endpoint(value):
    require(type(value) is dict and set(value) == {'path', 'uid'}
            and type(value['uid']) is int and value['uid'] == _GUARD_UID,
            'current_reviewer_guard_endpoint')
    path = _path(value['path'])
    require(path.is_relative_to('/run') and path.parent != Path('/run')
            and not path.is_relative_to(REVIEW_SOCKET.parent)
            and not any(path.is_relative_to(root) for root in _LEGACY_ROOTS), 'current_reviewer_guard_endpoint')
    return OwnerEndpoint(path, _GUARD_UID)


def _site(config, pin, enrolled, bootstrap):
    fields = {'schema', 'release_sha256', 'profile_sha256', 'quota_account_sha256',
              'enrolled_source_sha256', 'profile_source_sha256', 'guard_endpoint',
              'timeout_seconds', 'enable_retirement'}
    require(type(config) is dict and set(config) == fields
            and config['schema'] == 'uif.current-reviewer-host/1' and digest(config) == pinned_sha(pin)
            and type(config['timeout_seconds']) is int and 5 <= config['timeout_seconds'] <= 600
            and type(config['enable_retirement']) is bool, 'current_reviewer_site')
    require(type(enrolled) is dict and enrolled.get('schema') == 'uif.ordinary-foo-reviewer-host/1'
            and digest(enrolled) == pinned_sha(config['enrolled_source_sha256'])
            and type(bootstrap) is dict and bootstrap.get('schema') == 'uif.review-profile-bootstrap/1'
            and digest(bootstrap) == pinned_sha(config['profile_source_sha256']), 'current_reviewer_source')
    profile_sha256 = pinned_sha(config['profile_sha256'])
    profile = bootstrap['profile']
    provenance = enrolled['runner_provenance']
    require(type(profile) is dict and type(provenance) is dict
            and (enrolled['profile_sha256'], bootstrap['profile_sha256'], digest(profile)) == (profile_sha256,) * 3
            and digest(provenance) == profile.get('runner_provenance_sha256')
            and profile.get('reviewer_uid') == _REVIEWER_UID, 'current_reviewer_runner_provenance')
    custody = enrolled['custody']
    require(type(custody) is dict and set(custody) == {'reviewer_uid', 'native_uid', 'directory', 'reviewer'}
            and (custody['reviewer_uid'], custody['native_uid']) == (_REVIEWER_UID, _NATIVE_UID)
            and all(custody[field] == bootstrap.get(field) for field in custody), 'current_reviewer_custody')
    custody = ReviewCustody(_path(custody['directory']), AuthorityIdentity(**custody['reviewer']),
                            _REVIEWER_UID, _NATIVE_UID)
    stock = enrolled['stock_codex']
    # The Native route pins the accountId reported by account/rateLimits/read.
    # The historical login belongs to the guard's separate account check.
    account = pinned_sha(config['quota_account_sha256'])
    require(type(stock) is dict and stock.get('included_only') is True
            and type(stock.get('plan_type')) is str and stock['plan_type'].lower() not in {'', 'free', 'unknown', 'none'}
            and type(stock.get('user_id')) is str and bool(stock['user_id'])
            and stock.get('model') == profile.get('model'), 'current_reviewer_account')
    return dict(custody=custody, profile_sha256=profile_sha256, reviewer_account_sha256=account,
                host_runner=_ReadOnlyRunnerProvenance(provenance), guard_endpoint=_guard_endpoint(config['guard_endpoint']),
                release_sha256=pinned_sha(config['release_sha256']), timeout_seconds=config['timeout_seconds'],
                enable_retirement=config['enable_retirement'])


def run_current_reviewer():
    """Load the three protected sources and serve only the current review role."""
    require(not sys.argv[1:] and sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode
            and os.getresuid() == os.getresgid() == (_REVIEWER_UID,) * 3, 'current_reviewer_role')
    material = _site(protected_record(_CONFIG), os.environ.get(_CONFIG_PIN_ENV, ''),
                     protected_record(_ENROLLED_SOURCE), protected_record(_PROFILE_SOURCE))
    # Per-request transport checks the kernel peer and release/profile pins.
    # The reviewer can wait for its enrolled guard to return after startup.
    asyncio.run(run_foo_current_guarded_review(**material))


def main():
    try:
        run_current_reviewer()
    except (Hold, OSError, TypeError, ValueError, KeyError):
        print('Current Foo reviewer startup held. Reconcile the protected role inputs.', file=sys.stderr)
        raise SystemExit(78) from None


if __name__ == '__main__':
    main()
