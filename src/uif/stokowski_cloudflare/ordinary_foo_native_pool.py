"""Bind the enrolled ordinary reviewer to Foo's active Native Pool."""

import asyncio
from hashlib import sha256
import os
from pathlib import Path
import stat
from types import ModuleType

from ..effect_authority import AuthorityIdentity, pinned_sha
from ..handoff_store import Hold, decode, require
from .ordinary_guarded_evaluator import GuardedEvaluatorProfile
from .ordinary_pool_owner_review import OrdinaryPoolReviewOwner, OrdinaryPoolReviewTrust
from .ordinary_pool_review_launch import bind_pool_review_launch
from .ordinary_review_journal import ReviewCustody
from .stock_codex import StockCodexBinding

_POOL = Path('/var/lib/uif-stokowski/runtime/pool')
_STAGE = _POOL.parent / 'ordinary-review'
_POLICY = Path('/etc/uif-stokowski/capacity-policy.json')
_CAPACITY = Path('/opt/uif-stokowski/releases/2d2782862330fdc738ebce6d125a9e254ca80f44/capacity/symphony_capacity.py')
_INSTALL_ROOT = _CAPACITY.parents[3]


def _protected_bytes(path, pin):
    for directory in path.parents:
        info = directory.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022,
                'ordinary_foo_native_pool_path')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and info.st_nlink == 1
                and not info.st_mode & 0o022 and 0 < info.st_size <= 128_000,
                'ordinary_foo_native_pool_custody')
        raw = stream.read(128_001)
    require(len(raw) == info.st_size and sha256(raw).hexdigest() == pinned_sha(pin),
            'ordinary_foo_native_pool_pin')
    return raw


def _private_directory(path, *, create=True):
    if create:
        path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    require(stat.S_ISDIR(info.st_mode) and (info.st_uid, info.st_gid) == (1000, 1000)
            and stat.S_IMODE(info.st_mode) == 0o700, 'ordinary_foo_native_pool_stage')


def build_foo_native_pool_owner(*, config, stock, projects, core_route=None, enable_retirement=False):
    """Load only the selected release's fixed profile and installed capacity code."""
    require(type(enable_retirement) is bool and (not enable_retirement or core_route is not None)
            and type(config) is dict and set(config) - {'capacity_module_path'} == {
                'schema', 'profile', 'profile_sha256', 'reviewer', 'review_custody',
                'capacity_module_sha256', 'capacity_policy_sha256', 'quota_limit_id',
                'quota_account_sha256', 'timeout_seconds'}
            and config['schema'] == 'uif.ordinary-foo-native-pool/1'
            and (set(projects) == {'UIF', 'OffMenu'} or core_route is not None and set(projects) == {'UIF'})
            and os.getresuid() == os.getresgid() == (1000,) * 3,
            'ordinary_foo_native_pool_config')
    try:
        profile = GuardedEvaluatorProfile(**config['profile'])
        pin = pinned_sha(config['profile_sha256'])
        quota_account = pinned_sha(config['quota_account_sha256'])
        require(profile.reviewer_uid == 883 and profile.fingerprint() == pin
                and type(stock) is StockCodexBinding,
                'ordinary_foo_native_pool_profile')
        if core_route is not None:
            from ..provider_pool import ProviderRoute
            # As in the stock native writer, this digest identifies the
            # accountId in account/rateLimits/read, rather than its login.
            require(type(core_route) is ProviderRoute and core_route.account_sha256 == quota_account,
                    'ordinary_foo_native_pool_quota_account')
        custody = ReviewCustody(Path(config['review_custody']),
                                AuthorityIdentity(**config['reviewer']), profile.reviewer_uid, 1000)
        policy = decode(_protected_bytes(_POLICY, config['capacity_policy_sha256']), limit=128_000)
        symphony = policy['symphony']
        require(symphony['pool_path'] == str(_POOL), 'ordinary_foo_native_pool_policy')
        module_path = config.get('capacity_module_path', str(_CAPACITY))
        require(type(module_path) is str, 'ordinary_foo_native_pool_module_path')
        module_path = Path(module_path)
        require(module_path.is_relative_to(_INSTALL_ROOT) and '..' not in module_path.parts
                and module_path.name == _CAPACITY.name and module_path.parent.name == 'capacity',
                'ordinary_foo_native_pool_module_path')
        capacity = ModuleType('_uif_foo_capacity')
        capacity.__file__ = str(module_path)
        exec(compile(_protected_bytes(module_path, config['capacity_module_sha256']), str(module_path),
                     'exec', dont_inherit=True), capacity.__dict__)
        for directory in (_STAGE, _STAGE / 'operations', _STAGE / 'records'):
            _private_directory(directory, create=core_route is None)

        async def provider_proof():
            try:
                return await stock.pool_provider_proof(
                    session_ceiling=symphony['provider_session_ceiling'],
                    limit_id=config['quota_limit_id'], account_sha256=quota_account)
            except (TimeoutError, OSError, stock._connection_error):
                raise Hold('ordinary_foo_native_pool_provider_unavailable') from None

        # The synchronous historical controller runs outside the Core loop.
        # The current owner awaits the same authenticated quota reader directly.
        def provider():
            return asyncio.run(provider_proof())

        current = {} if core_route is None else {
            'core_profile': profile, 'core_route': core_route, 'core_provider': provider_proof,
            'core_timeout_seconds': config['timeout_seconds'], 'core_slot_root': _STAGE,
        }
        if enable_retirement:
            from ..stokowski_trial_core_binding import installed_core_main_pid
            from .ordinary_review_generation import CoreReviewGenerationCustody
            current['core_generation'] = CoreReviewGenerationCustody(installed_core_main_pid)
        owner = OrdinaryPoolReviewOwner(
            custody=custody,
            trust=OrdinaryPoolReviewTrust(
                owner_uid=1000, pool_root=_POOL, capacity=policy, provider=provider,
                host=lambda: capacity.host_snapshot(_POOL), resources=symphony['default_resources'],
                role_policy_sha256=profile.role_policy_sha256, profile_sha256=pin,
                reviewer_uid=profile.reviewer_uid, operation_root=_STAGE / 'operations'),
            record_root=_STAGE / 'records', pool_class=capacity.Pool,
            prepare_launch=bind_pool_review_launch(
                profile=profile, allow_review=True, timeout_seconds=config['timeout_seconds']),
            admission_errors=(capacity.AdmissionError,), **current,
        )
    except (KeyError, TypeError, OSError) as error:
        raise Hold('ordinary_foo_native_pool_config') from error
    return pin, owner


def bind_foo_native_pool(*, config, composition, projects):
    pin, owner = build_foo_native_pool_owner(config=config, stock=composition.managed_codex,
                                              projects=projects)
    composition.install_ordinary_pool_review_preparer(owner.prepare)
    return pin, owner.lookup, owner.settle
