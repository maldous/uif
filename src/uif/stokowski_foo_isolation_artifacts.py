"""Protected, immutable coupled package checks, separate from live selection.

The installer binds independently pinned manifest/review paths. This reader has
no write, service-control, subprocess or network port. A launch-overlay manifest
is not a coupled release. Review attests inventory completeness; these checks
verify every declared byte, preimage, custody and role binding on every call.
The final manifest stays outside its payload graph (no self-referential digest).
"""
from dataclasses import asdict, dataclass
import errno
from hashlib import sha256
import os
from pathlib import Path
import stat
from time import time

from .effect_authority import pinned_sha
from .handoff_store import decode, digest, require
from .stokowski_foo_held_cutover import HeldOverlayIntent

ROLES = ('accounting', 'authority', 'control', 'custody', 'feed', 'installer',
         'native', 'probe', 'publisher', 'source', 'standby')
DIRECTIONS = ('predecessor', 'forward', 'inverse')
KINDS = {'code', 'configuration', 'service', 'socket', 'selector', 'startup', 'reader'}
LIMIT = 16 * 1024 * 1024
UNCHANGED_ANCHOR_ROLES = frozenset({'authority', 'standby', 'accounting', 'feed'})


def _path(value):
    require(type(value) is str and value.startswith('/') and str(Path(value)) == value
            and '..' not in Path(value).parts and value != '/', 'foo_isolation_artifact_path')
    return Path(value)


def _root():
    require(os.getresuid() == (0, 0, 0), 'foo_isolation_artifact_root')


def _acl(fd):
    try:
        return os.getxattr(fd, 'system.posix_acl_access').hex()
    except OSError as error:
        if error.errno in (errno.ENODATA, errno.ENOTSUP):
            return None
        raise


def _metadata(value):
    require(type(value) is dict and set(value) == {'uid', 'gid', 'mode', 'acl'}
            and all(type(value[k]) is int and value[k] >= 0 for k in ('uid', 'gid', 'mode'))
            and value['uid'] == 0 and value['mode'] <= 0o777 and not value['mode'] & 0o022
            and (value['acl'] is None or type(value['acl']) is str
                 and len(value['acl']) <= 8192 and len(value['acl']) % 2 == 0
                 and all(c in '0123456789abcdef' for c in value['acl'])),
            'foo_isolation_artifact_metadata')
    return value


def _read(path, expected, custody=None):
    """Open via pinned root-owned directory FDs; refuse links and mutable custody."""
    _root()
    path = _path(str(path))
    pinned_sha(expected)
    fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        for component in path.parts[1:-1]:
            next_fd = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
                              | os.O_CLOEXEC, dir_fd=fd)
            os.close(fd)
            fd = next_fd
            info = os.fstat(fd)
            require(info.st_uid == 0 and not info.st_mode & 0o022,
                    'foo_isolation_artifact_directory')
        source = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
                         | os.O_CLOEXEC, dir_fd=fd)
        with os.fdopen(source, 'rb') as stream:
            before = os.fstat(stream.fileno())
            require(stat.S_ISREG(before.st_mode) and before.st_uid == 0 and before.st_nlink == 1
                    and not before.st_mode & 0o022 and 0 < before.st_size <= LIMIT,
                    'foo_isolation_artifact_custody')
            initial_acl = _acl(stream.fileno())
            if custody is not None:
                require(dict(uid=before.st_uid, gid=before.st_gid,
                             mode=stat.S_IMODE(before.st_mode), acl=initial_acl)
                        == _metadata(custody), 'foo_isolation_artifact_custody_mismatch')
            raw = stream.read(LIMIT + 1)
            after = os.fstat(stream.fileno())
            named = os.stat(path.name, dir_fd=fd, follow_symlinks=False)
            keys = ('st_dev', 'st_ino', 'st_uid', 'st_gid', 'st_mode', 'st_nlink',
                    'st_size', 'st_mtime_ns', 'st_ctime_ns')
            require(all(getattr(before, key) == getattr(after, key) == getattr(named, key)
                        for key in keys) and _acl(stream.fileno()) == initial_acl
                    and len(raw) == before.st_size and sha256(raw).hexdigest() == expected,
                    'foo_isolation_artifact_changed')
            return raw
    finally:
        os.close(fd)


def _json(raw):
    return decode(raw, limit=LIMIT)


def _binding(raw, intent, release, predecessor=None):
    row = _json(raw)
    if row.get('schema') == 'uif.foo-normal-owner-configuration/3':
        # The legacy grant and endpoints remain byte-for-byte the same after
        # canonical projection. Only the barrier and physical selection are new.
        prior = _json(predecessor)
        gate = row.get('writer_barrier')
        require(prior.get('schema') == 'uif.foo-normal-owner-configuration/1'
                and 'writer_barrier' not in prior and 'physical_release_sha256' not in prior
                and prior.get('installation_sha256') == intent.installation_sha256
                and pinned_sha(prior.get('release_sha256')) not in (
                    intent.successor_release_sha256, intent.inverse_release)
                and type(gate) is dict and set(gate) == {'directory', 'device', 'inode', 'operation_sha256'}
                and gate['operation_sha256'] == intent.operation_sha256
                and all(type(gate[k]) is int and gate[k] > 0 for k in ('device','inode'))
                and _path(gate['directory'])
                and digest(row) == digest(dict(prior, schema='uif.foo-normal-owner-configuration/3',
                    physical_release_sha256=release, writer_barrier=gate)),
                'foo_isolation_artifact_release_binding')
        return
    require('physical_release_sha256' not in row, 'foo_isolation_artifact_release_binding')
    require(row.get('installation_sha256') == intent.installation_sha256
            and any(key in row for key in ('release_sha256', 'release_binding_sha256'))
            and all(row[key] == release for key in ('release_sha256', 'release_binding_sha256')
                    if key in row), 'foo_isolation_artifact_release_binding')


def validate_unchanged_anchors(members, directions, anchors):
    """Validate roles that deliberately retain their measured predecessor image.

    Every owned member and its custody remains identical in predecessor,
    forward and inverse. The matching service binding remains identical too.
    """
    require(type(anchors) is dict and set(anchors) <= UNCHANGED_ANCHOR_ROLES,
            'foo_isolation_artifact_anchors')
    normal = {}
    for role, anchor in anchors.items():
        require(type(anchor) is dict and set(anchor) == {'members', 'service_plan_sha256'}
                and type(anchor['members']) is list and anchor['members']
                and len(anchor['members']) == len(set(anchor['members'])),
                'foo_isolation_artifact_anchor')
        pinned_sha(anchor['service_plan_sha256'])
        bindings = [directions[direction]['roles'][role] for direction in DIRECTIONS]
        binding = bindings[0]
        require(all(value == binding for value in bindings[1:])
                and binding['startup'] is None and binding['readers'] == [],
                'foo_isolation_artifact_anchor_binding')
        owned = {target for target, row in members.items() if row['role'] == role}
        shared = set()
        launcher = binding['launcher']
        if (role in ('accounting', 'feed') and launcher in members
                and members[launcher]['role'] == 'shared'):
            peer = 'feed' if role == 'accounting' else 'accounting'
            require(peer in anchors
                    and directions['predecessor']['roles'][peer]['launcher'] == launcher
                    and all(directions[direction]['roles'][peer]['launcher'] == launcher
                            for direction in DIRECTIONS), 'foo_isolation_artifact_anchor_shared')
            shared.add(launcher)
        expected = owned | shared
        require(set(anchor['members']) == expected, 'foo_isolation_artifact_anchor_members')
        for target in anchor['members']:
            require(target in members, 'foo_isolation_artifact_anchor_members')
            images = [members[target][direction] for direction in DIRECTIONS]
            require(images[0] is not None and all(
                    dict(sha256=image['artifact']['sha256'], custody=image['custody']) ==
                    dict(sha256=images[0]['artifact']['sha256'], custody=images[0]['custody'])
                    for image in images[1:]),
                    'foo_isolation_artifact_anchor_image')
        normal[role] = dict(members=sorted(anchor['members']),
                            service_plan_sha256=anchor['service_plan_sha256'])
    return normal


@dataclass(frozen=True)
class IsolationArtifacts:
    verify_reviewed_packages: object
    verify_effective_state: object


def bind_foo_isolation_artifacts(*, manifest_path, manifest_sha256,
                                 review_path, review_sha256, observe_effective,
                                 installer_enrollment_sha256, verify_enrolled_review, clock=time, repair=None):
    """Return issuer callable (intent, original), plus independent effective check.

    Schema ``uif.foo-isolation-coupled-artifacts/1`` contains installation_sha256,
    operation_sha256, held_intent_sha256, custody_sha256, members, directions.
    Each members[target] has role, kind, predecessor/forward/inverse. Each image
    is null (reviewed absence) or {artifact:{path,sha256}, custody:{uid,gid,mode,acl}}.
    Each direction has release_sha256, selector, configuration, roles. Each of
    the eleven roles binds launcher, configuration, service, startup, readers,
    sockets (target paths). The Native selector pins launcher_sha256 and release_sha256. Shared and
    role JSON configurations bind installation_sha256 and release_sha256 (or
    release_binding_sha256). Legacy predecessor configurations retain their exact
    reviewed original release bindings; predecessor startup may be null and
    readers empty because isolated startup did not exist yet. Unchanged members
    must still appear in all images. Shared role configuration must be the
    selected configuration. Only Feed and Accounting can share a launcher,
    and both must name that exact measured code target. Service-specific wrapper semantics remain
    subject to the exact protected review; no direct-ExecStart shape is invented.

    Review schema ``uif.foo-isolation-package-review/1`` binds manifest_sha256,
    operation_sha256, held_intent_sha256, reviewer, installer, scope, accepted.
    Ordinary scope requires distinct reviewer/installer. The explicitly approved
    bootstrap scope ``bootstrap-isolation`` permits self-review only when the
    authenticated installer enrollment confirms its grant for this exact
    operation, manifest, held intent and review pin. Names alone prove nothing.
    verify_enrolled_review(request) must authenticate that existing grant against
    installer_enrollment_sha256, including review independence for ordinary work.
    It must reject replay of the bootstrap grant for any different operation.
    This callback is mandatory; these files cannot enroll their own reviewer.

    observe_effective(direction) is a separately enrolled authenticated reader,
    not a filesystem argument. Its exact response is documented by expected in
    verify_effective_state below, plus observed_at (whole UTC epoch seconds, measured during
    each authenticated read). It must report actual disk/manager role/socket
    selection, never echo this manifest. Package verification never calls it.
    """
    manifest_path, review_path = _path(str(manifest_path)), _path(str(review_path))
    pinned_sha(manifest_sha256)
    pinned_sha(review_sha256)
    pinned_sha(installer_enrollment_sha256)
    require(manifest_path != review_path and callable(observe_effective) and callable(clock)
            and callable(verify_enrolled_review),
            'foo_isolation_artifact_binding')

    def verify(intent, original):
        _root()
        require(type(intent) is HeldOverlayIntent and type(original) is dict
                and original.get('manifest') == manifest_sha256
                and original.get('held_intent_sha256') == digest(asdict(intent)),
                'foo_isolation_artifact_original')
        manifest = _json(_read(manifest_path, manifest_sha256))
        review = _json(_read(review_path, review_sha256))
        require(set(manifest) in ({'schema', 'installation_sha256', 'operation_sha256',
                    'held_intent_sha256', 'custody_sha256', 'members', 'directions'},
                    {'schema', 'installation_sha256', 'operation_sha256',
                    'held_intent_sha256', 'custody_sha256', 'members', 'directions', 'unchanged_anchors'})
                and manifest['schema'] == 'uif.foo-isolation-coupled-artifacts/1'
                and manifest['installation_sha256'] == intent.installation_sha256
                and manifest['operation_sha256'] == intent.operation_sha256
                and manifest['held_intent_sha256'] == digest(asdict(intent))
                and manifest['custody_sha256'] == intent.custody_sha256,
                'foo_isolation_artifact_manifest')
        require(set(review) == {'schema', 'manifest_sha256', 'operation_sha256',
                    'held_intent_sha256', 'reviewer', 'installer', 'scope', 'accepted'}
                and review['schema'] == 'uif.foo-isolation-package-review/1'
                and review['manifest_sha256'] == manifest_sha256
                and review['operation_sha256'] == intent.operation_sha256
                and review['held_intent_sha256'] == digest(asdict(intent))
                and review['accepted'] is True
                and all(type(review[k]) is str and 0 < len(review[k]) <= 128
                        for k in ('reviewer', 'installer'))
                and review['scope'] in ('ordinary', 'bootstrap-isolation')
                and (review['scope'] == 'bootstrap-isolation'
                     or review['reviewer'] != review['installer']), 'foo_isolation_artifact_review')
        review_request = dict(installer_enrollment_sha256=installer_enrollment_sha256,
            installation_sha256=intent.installation_sha256,
            operation_sha256=intent.operation_sha256,
            manifest_sha256=manifest_sha256, held_intent_sha256=digest(asdict(intent)),
            review_sha256=review_sha256, scope=review['scope'], reviewer=review['reviewer'],
            installer=review['installer'])
        require(verify_enrolled_review(review_request) is True,
                'foo_isolation_artifact_review_authentication')
        members, directions = manifest['members'], manifest['directions']
        require(type(members) is dict and 0 < len(members) <= 4096
                and type(directions) is dict and set(directions) == set(DIRECTIONS),
                'foo_isolation_artifact_inventory')
        payloads = {}
        for target, member in members.items():
            _path(target)
            require(type(member) is dict and set(member) == {'role', 'kind', *DIRECTIONS}
                    and type(member['role']) is str and member['role'] in (*ROLES, 'shared')
                    and type(member['kind']) is str and member['kind'] in KINDS,
                    'foo_isolation_artifact_member')
            require(any(member[d] is not None for d in DIRECTIONS), 'foo_isolation_artifact_empty')
            for direction in DIRECTIONS:
                image = member[direction]
                if image is None:
                    continue
                require(type(image) is dict and set(image) == {'artifact', 'custody'}
                        and type(image['artifact']) is dict
                        and set(image['artifact']) == {'path', 'sha256'}, 'foo_isolation_artifact_image')
                _metadata(image['custody'])
                artifact = _path(image['artifact']['path'])
                require(artifact not in (manifest_path, review_path), 'foo_isolation_artifact_cycle')
                if str(artifact) in members:
                    require(str(artifact) == target and (
                            artifact.name == 'receiver.json'
                            and member['role'] in ('authority', 'standby')
                            and member['kind'] == 'configuration')
                            and all(member[d] == image for d in DIRECTIONS),
                            'foo_isolation_artifact_live_alias')
                payloads[direction, target] = _read(artifact, image['artifact']['sha256'], image['custody'])
        releases = dict(predecessor=intent.predecessor_release_sha256,
                        forward=intent.successor_release_sha256, inverse=intent.inverse_release)
        prior_shared = None
        for direction, release in releases.items():
            selected = directions[direction]
            require(type(selected) is dict and set(selected) == {
                'release_sha256', 'selector', 'configuration', 'roles'}
                and selected['release_sha256'] == release and type(selected['roles']) is dict
                and set(selected['roles']) == set(ROLES), 'foo_isolation_artifact_roles')
            def member_for(target, role, kinds):
                require(type(target) is str and target in members
                        and members[target]['role'] == role and members[target]['kind'] in kinds
                        and (direction, target) in payloads, 'foo_isolation_artifact_role_member')
                return payloads[direction, target]
            selector = _json(member_for(selected['selector'], 'shared', {'selector'}))
            require(selector.get('release_sha256') == release,
                    'foo_isolation_artifact_selector_release')
            shared = member_for(selected['configuration'], 'shared', {'configuration'})
            if direction == 'predecessor':
                prior_shared = shared
            else:
                _binding(shared, intent, release, prior_shared)
            for role, binding in selected['roles'].items():
                anchored = role in manifest.get('unchanged_anchors', {})
                require(type(binding) is dict and set(binding) == {
                    'launcher', 'configuration', 'service', 'startup', 'readers', 'sockets'}
                    and type(binding['readers']) is list
                    and (direction == 'predecessor' or bool(binding['readers']) or anchored)
                    and type(binding['sockets']) is list
                    and all(type(t) is str for t in binding['readers'] + binding['sockets'])
                    and len(binding['readers']) == len(set(binding['readers']))
                    and len(binding['sockets']) == len(set(binding['sockets']))
                    and (direction == 'predecessor' or role != 'publisher' or bool(binding['sockets'])), 'foo_isolation_artifact_role')
                launcher_owner = role
                if role in ('accounting', 'feed'):
                    peer = selected['roles']['accounting' if role == 'feed' else 'feed']
                    if type(peer) is dict and peer.get('launcher') == binding['launcher']:
                        launcher_owner = 'shared'
                launcher = member_for(binding['launcher'], launcher_owner, {'code'})
                member_for(binding['service'], role, {'service'})
                if (direction != 'predecessor' or binding['startup'] is not None) and not anchored:
                    member_for(binding['startup'], role, {'startup', 'configuration', 'code'})
                config = (shared if binding['configuration'] == selected['configuration']
                          else member_for(binding['configuration'], role, {'configuration'}))
                if direction != 'predecessor' and not anchored:
                    _binding(config, intent, release, prior_shared)
                # Legacy preimages may intentionally bind a base configuration
                # release beneath the selected overlay. Their reviewed byte and
                # role-target identity remains exact; never rebind the preimage.
                record = _json(config)
                require('role' not in record or record['role'] == role,
                        'foo_isolation_artifact_role_identity')
                for target in binding['readers']:
                    member_for(target, role, {'reader'})
                for target in binding['sockets']:
                    member_for(target, role, {'socket'})
                if role == 'native':
                    require(selector.get('launcher_sha256') == sha256(launcher).hexdigest(),
                            'foo_isolation_artifact_selector')
                    if 'stage' in selector:
                        require(str(_path(selector['stage']) / 'launch.py') == binding['launcher'],
                                'foo_isolation_artifact_selector')
        anchors = validate_unchanged_anchors(members, directions,
            manifest.get('unchanged_anchors', {}))
        for role in anchors:
            config = directions['predecessor']['roles'][role]['configuration']
            anchor_config = member_for(config, role, {'configuration'})
            row = _json(anchor_config)
            require(not {'physical_release_sha256', 'release_sha256', 'release_binding_sha256'}
                    .intersection(row), 'foo_isolation_artifact_anchor_configuration')
        if 'successor_control_sha256' in original:
            control_pin = pinned_sha(original['successor_control_sha256'])
            readers = directions['forward']['roles']['control']['readers']
            require(sum(members[path]['forward']['artifact']['sha256'] == control_pin
                        for path in readers) == 1, 'foo_isolation_artifact_control_enrollment')
        # Caller retains the installer exclusion; this is a sequential reader,
        # not an atomic snapshot or a replacement release lock.
        _read(manifest_path, manifest_sha256)
        _read(review_path, review_sha256)
        require(verify_enrolled_review(review_request) is True,
                'foo_isolation_artifact_review_authentication')
        return manifest

    def verify_reviewed_packages(intent, original):
        verify(intent, original)
        return True

    def verify_effective_state(intent, original, direction):
        require(direction in DIRECTIONS, 'foo_isolation_artifact_direction')
        manifest = verify(intent, original)
        expected = dict(installation_sha256=intent.installation_sha256,
            manifest_sha256=manifest_sha256, direction=direction,
            release_sha256=manifest['directions'][direction]['release_sha256'],
            roles=manifest['directions'][direction]['roles'],
            selector=manifest['directions'][direction]['selector'],
            configuration=manifest['directions'][direction]['configuration'],
            members={target: None if row[direction] is None else dict(
                sha256=row[direction]['artifact']['sha256'], custody=row[direction]['custody'])
                for target, row in manifest['members'].items()})
        if manifest.get('unchanged_anchors'):
            expected['unchanged_anchor_service_plans'] = {
                role: anchor['service_plan_sha256']
                for role, anchor in manifest['unchanged_anchors'].items()}
        if repair is not None:
            require(direction == 'forward', 'foo_repair_direction')
            expected['members'] = repair.project(expected['members'])
            expected['repair_sha256'] = pinned_sha(repair.terminal_sha256)
        # An observation timestamp is only useful when tied to the actual
        # authenticated read that returned it.  Bracket each read; never turn
        # elapsed verification time into an outcome or a retry decision.
        first_before = clock()
        observed = observe_effective(direction)
        first_after = clock()
        require(type(observed) is dict and type(observed.get('observed_at')) is int
                and type(first_before) in (int, float) and type(first_after) in (int, float)
                and int(first_before) <= observed['observed_at'] <= first_after
                and {k: v for k, v in observed.items() if k != 'observed_at'} == expected,
                'foo_isolation_artifact_effective')
        verify(intent, original)
        # Take an unconditional second event-bound observation after complete
        # package verification.  Equal timestamps are valid at integer-second
        # resolution, so the authenticated observer must actually
        # run twice. Timestamps alone cannot distinguish same-tick reads.
        refresh_before = clock()
        refreshed = observe_effective(direction)
        refresh_after = clock()
        require(type(refreshed) is dict and type(refreshed.get('observed_at')) is int
                and type(refresh_before) in (int, float) and type(refresh_after) in (int, float)
                and int(refresh_before) <= refreshed['observed_at'] <= refresh_after
                and refreshed['observed_at'] >= observed['observed_at']
                and {key: value for key, value in refreshed.items() if key != 'observed_at'} == expected
                and {key: value for key, value in refreshed.items() if key != 'observed_at'}
                    == {key: value for key, value in observed.items() if key != 'observed_at'},
                'foo_isolation_artifact_effective_refresh')
        return True

    return IsolationArtifacts(verify_reviewed_packages, verify_effective_state)
