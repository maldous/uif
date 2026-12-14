"""Create the prospective UIF stop-generation original for successor Control.

This is deliberately a narrow, root-owned enrollment action.  It does not stop
a unit, unpause a project, or reconstruct an old stop state.  The only record it
can create is the ``user_stop: false`` generation already pinned by a protected
successor-Control enrollment.  A caller must present an explicit prospective
operator intent and an authenticated current local Control identity.
"""
from dataclasses import dataclass
from hashlib import sha256
from tools.delivery.render_foo_coupled_units import parse_effective_command
from tools.delivery.render_foo_normal_control_site import render
from uif.stokowski_foo_isolation_effective import _plan, _default_read_unit, _unit_digest
from uif.stokowski_foo_isolation_artifacts import _read
from pathlib import Path
import os

from uif.handoff_store import Hold, decode, digest, require, wire
from uif.stokowski_cloudflare.ordinary_provisioning import (
    _protected_directory, _publish_at, _read_record_at,
)
from uif.stokowski_cloudflare.remote_authority import protected_record
from uif.stokowski_foo_admission_publication_transport import (
    ControlProcessIdentity, bind_control_systemd_identity,
)
from uif.stokowski_foo_isolation_control import _validate_control
from uif.stokowski_foo_normal_owner_configuration import read_foo_normal_owner_configuration


_INTENT_SCHEMA = 'uif.foo-project-stop-operator-intent/1'
_BOOTSTRAP_INTENT_SCHEMA = 'uif.foo-project-stop-bootstrap-operator-intent/1'
_BOOTSTRAP_ORIGINAL_SCHEMA = 'uif.foo-project-stop-bootstrap-original/1'
_STOP_SCHEMA = 'uif.foo-control-user-stop/1'
_LIMIT = 64 * 1024


@dataclass(frozen=True)
class ProjectStopEnrollment:
    """Receipt for a create-only stop-generation original."""

    path: Path
    sha256: str
    created: bool


@dataclass(frozen=True)
class BootstrapProjectStopEnrollment:
    """Receipt for a bootstrap record plus its separately retained intent."""

    stop: ProjectStopEnrollment
    operator_original_path: Path
    operator_original_sha256: str
    operator_original_created: bool


def _absolute(value, reason):
    path = Path(value)
    require(path.is_absolute() and path != Path('/') and '..' not in path.parts, reason)
    return path


def _control_enrollment(path, pin, binding, intent, projects):
    """Read the installed record; supplied expectations cannot stand in for it."""
    path = _absolute(path, 'foo_project_stop_enrollment_path')
    row = protected_record(path)
    return path, _validate_control(row, pin, binding, intent, projects)


def _operator_intent(value, *, control, enrollment_path, enrollment_pin, enrollment):
    """Validate an explicit future action, never a recovered historical event."""
    require(type(value) is dict and set(value) == {
        'schema', 'project', 'installation_sha256', 'operation_sha256',
        'successor_control_sha256', 'user_stop_path', 'user_stop_generation',
        'user_stop', 'control_identity',
    } and value['schema'] == _INTENT_SCHEMA and value['project'] == 'UIF'
        and value['installation_sha256'] == enrollment['installation_sha256']
        and value['operation_sha256'] == enrollment['operation_sha256']
        and value['successor_control_sha256'] == enrollment_pin
        and value['user_stop_path'] == str(_absolute(enrollment['user_stop_path'],
                                                       'foo_project_stop_path'))
        and type(value['user_stop_generation']) is int
        and value['user_stop_generation'] == enrollment['user_stop_generation']
        and value['user_stop'] is False
        and type(value['control_identity']) is dict
        and set(value['control_identity']) == {'pid', 'invocation'},
        'foo_project_stop_operator_intent')
    identity = ControlProcessIdentity(**value['control_identity'])
    require(identity == control, 'foo_project_stop_operator_identity')
    # Canonical input makes the caller's evidence a single exact request rather
    # than a bag of loosely associated historical fields.
    require(wire(value) == wire(decode(wire(value), limit=_LIMIT)),
            'foo_project_stop_operator_intent')
    return identity


def _record(enrollment):
    return dict(schema=_STOP_SCHEMA, project='UIF',
                installation_sha256=enrollment['installation_sha256'],
                operation_sha256=enrollment['operation_sha256'],
                generation=enrollment['user_stop_generation'], user_stop=False)


def _bootstrap_operator_intent(value, *, enrollment, enrollment_path, enrollment_pin, supplied_sha256):
    """Validate explicit root-operator intent without claiming Control approved it."""
    require(type(value) is dict and set(value) == {
        'schema', 'project', 'installation_sha256', 'operation_sha256',
        'successor_control_sha256', 'user_stop_path', 'user_stop_generation', 'user_stop',
    } and value['schema'] == _BOOTSTRAP_INTENT_SCHEMA and value['project'] == 'UIF'
        and value['installation_sha256'] == enrollment['installation_sha256']
        and value['operation_sha256'] == enrollment['operation_sha256']
        and value['successor_control_sha256'] == enrollment_pin
        and value['user_stop_path'] == str(_absolute(enrollment['user_stop_path'],
                                                       'foo_project_stop_path'))
        and type(value['user_stop_generation']) is int
        and value['user_stop_generation'] == enrollment['user_stop_generation']
        and value['user_stop'] is False
        # The out-of-band approval pin covers both the canonical operator
        # intent and the protected record it is allowed to enroll.
        and digest(dict(operator_intent=value, successor_control_path=str(enrollment_path),
                        successor_control_sha256=enrollment_pin)) == supplied_sha256,
        'foo_project_stop_bootstrap_intent')
    return value


def _bootstrap_leaf(enrollment):
    return '.uif-project-stop-bootstrap-' + enrollment['operation_sha256'] + '.json'


def _bootstrap_original(*, operator_intent, operator_intent_sha256, enrollment_path,
                        enrollment_pin, normal_owner_path, normal_owner_pin,
                        config, identity, expected_stop):
    lineage = dict(successor_control_path=str(enrollment_path),
                   successor_control_sha256=enrollment_pin,
                   normal_owner_path=str(normal_owner_path),
                   normal_owner_sha256=normal_owner_pin,
                   stop_sha256=digest(expected_stop))
    return dict(schema=_BOOTSTRAP_ORIGINAL_SCHEMA, operator_intent=operator_intent,
                operator_intent_sha256=operator_intent_sha256, lineage=lineage,
                installation_sha256=config.installation_sha256,
                operation_sha256=operator_intent['operation_sha256'],
                control_unit=config.control_unit,
                control_identity=dict(pid=identity.pid, invocation=identity.invocation))


def verify_predecessor_control(*, effective_plan_path, effective_plan_sha256, retained_source_records,
                               normal_owner_path, normal_owner_sha256, config, intent,
                               enrollment_path, enrollment_sha256):
    """Resolve the active Control site without importing it or changing the operator original."""
    reason = 'foo_project_stop_active_control'
    plan = _plan(_read(effective_plan_path,effective_plan_sha256))
    prior = plan['directions']['predecessor']
    forward = plan['directions']['forward']
    unit = prior['units']['control']
    require(plan['installation_sha256'] == config.installation_sha256 == intent.installation_sha256
            and prior['release_sha256'] == intent.predecessor_release_sha256
            and forward['release_sha256'] == intent.successor_release_sha256
            and len([t for t in forward['roles']['control']['readers']
                     if Path(t).name == 'successor-control.json'
                     and forward['members'][t]['sha256'] == enrollment_sha256]) == 1
            and _read(enrollment_path,enrollment_sha256)
            and unit['unit'] == config.control_unit,reason)
    before = _default_read_unit(unit['unit'])
    require(_unit_digest(before) == unit['execstart_sha256'],reason)
    argv = parse_effective_command(before['ExecStart'])['argv']
    def flag(name):
        require(argv.count(name) == 1 and argv.index(name)+1 < len(argv)
                and not any(item.startswith(name+'=') for item in argv),reason)
        return argv[argv.index(name)+1]
    site, pin = flag('--site'),flag('--site-sha256')
    image = prior['members'].get(site)
    require(image is not None and image['sha256'] == pin,reason)
    raw = _read(Path(site),pin,image['custody'])
    require(sha256(raw).hexdigest() == pin and any(raw == render(
                configuration_path=normal_owner_path,configuration_sha256=normal_owner_sha256,
                retained_source_records=retained_source_records,publication_only=mode)
                for mode in (True,False))
            and _default_read_unit(unit['unit']) == before,reason)
    return True


def bootstrap_enroll_foo_project_stop(*, enrollment_path, enrollment_sha256, binding, intent, projects,
                                       operator_intent, operator_intent_sha256,
                                       normal_owner_path, normal_owner_sha256,
                                       effective_plan_path, effective_plan_sha256, retained_source_records,
                                       verify_installer_exclusion, read_paused_projects):
    """Root-only emergency bootstrap for a prospective UIF enrollment.

    This path is distinct from local-Control authorization.  It binds an
    externally supplied canonical operator-intent hash to independently read
    enrollment/configuration and a measured current Control identity. Root is
    a transport requirement only, never a substituted Control acknowledgement.
    """
    require(callable(verify_installer_exclusion) and callable(read_paused_projects)
            and type(projects) is tuple and os.getresuid() == (0, 0, 0),
            'foo_project_stop_bootstrap_binding')
    enrollment_path, enrollment = _control_enrollment(
        enrollment_path, enrollment_sha256, binding, intent, projects)
    normal_owner_path = _absolute(normal_owner_path, 'foo_project_stop_normal_owner_path')
    _bootstrap_operator_intent(operator_intent, enrollment=enrollment,
                               enrollment_path=enrollment_path, enrollment_pin=enrollment_sha256,
                               supplied_sha256=operator_intent_sha256)
    expected_stop = _record(enrollment)
    target = _absolute(enrollment['user_stop_path'], 'foo_project_stop_path')

    def observed():
        require(verify_installer_exclusion() is True and read_paused_projects() == projects,
                'foo_project_stop_bootstrap_prestate')
        _, current = _control_enrollment(enrollment_path, enrollment_sha256, binding, intent, projects)
        config = read_foo_normal_owner_configuration(normal_owner_path, normal_owner_sha256)
        require(current == enrollment and config.installation_sha256 == enrollment['installation_sha256'],
                'foo_project_stop_bootstrap_configuration')
        verify_predecessor_control(effective_plan_path=effective_plan_path,
            effective_plan_sha256=effective_plan_sha256,retained_source_records=retained_source_records,
            normal_owner_path=normal_owner_path,normal_owner_sha256=normal_owner_sha256,
            config=config,intent=intent,enrollment_path=enrollment_path,enrollment_sha256=enrollment_sha256)
        identity = bind_control_systemd_identity(config.control_unit)()
        require(type(identity) is ControlProcessIdentity, 'foo_project_stop_bootstrap_control')
        return config, identity

    config, identity = observed()
    original = _bootstrap_original(operator_intent=operator_intent,
        operator_intent_sha256=operator_intent_sha256, enrollment_path=enrollment_path,
        enrollment_pin=enrollment_sha256, normal_owner_path=normal_owner_path,
        normal_owner_pin=normal_owner_sha256, config=config, identity=identity,
        expected_stop=expected_stop)
    original_raw, stop_raw = wire(original), wire(expected_stop)
    leaf = _bootstrap_leaf(enrollment)
    with _protected_directory(target.parent, 0) as directory:
        current_config, current_identity = observed()
        require(current_config == config and current_identity == identity,
                'foo_project_stop_bootstrap_changed')
        before_original = _read_record_at(directory, leaf, 0)
        before_stop = _read_record_at(directory, target.name, 0)
        require(before_stop is None or before_original is not None,
                'foo_project_stop_bootstrap_missing_original')
        require(before_original is None or before_original == original_raw,
                'foo_project_stop_bootstrap_original')
        require(before_stop is None or before_stop == stop_raw,
                'foo_project_stop_bootstrap_stop')
        current_config, current_identity = observed()
        require(current_config == config and current_identity == identity,
                'foo_project_stop_bootstrap_changed')
        if before_original is None:
            original_created = _publish_at(directory, leaf, original_raw, 0)
        else:
            original_created = False
        require(_read_record_at(directory, leaf, 0) == original_raw,
                'foo_project_stop_bootstrap_original')
        current_config, current_identity = observed()
        require(current_config == config and current_identity == identity,
                'foo_project_stop_bootstrap_changed')
        if before_stop is None:
            stop_created = _publish_at(directory, target.name, stop_raw, 0)
        else:
            stop_created = False
        require(_read_record_at(directory, target.name, 0) == stop_raw,
                'foo_project_stop_bootstrap_stop')
        current_config, current_identity = observed()
        require(current_config == config and current_identity == identity,
                'foo_project_stop_bootstrap_changed')
    return BootstrapProjectStopEnrollment(
        ProjectStopEnrollment(target, digest(expected_stop), stop_created),
        target.parent/leaf, digest(original), original_created)


def enroll_foo_project_stop(*, enrollment_path, enrollment_sha256, binding, intent, projects,
                             operator_intent, authorize_local_control):
    """Create or reconcile one enrolled UIF stop generation.

    ``authorize_local_control`` is the already-enrolled local Control boundary.
    It receives canonical operator intent bytes and must return the exact current
    ``ControlProcessIdentity`` that authenticated that request.  It is not a
    writer permit: this function accepts only the future no-stop enrollment
    state that successor Control itself requires.
    """
    require(callable(authorize_local_control) and type(projects) is tuple,
            'foo_project_stop_binding')
    enrollment_path, enrollment = _control_enrollment(
        enrollment_path, enrollment_sha256, binding, intent, projects)
    authenticated = authorize_local_control(wire(operator_intent))
    require(type(authenticated) is ControlProcessIdentity, 'foo_project_stop_control')
    _operator_intent(operator_intent, control=authenticated,
                     enrollment_path=enrollment_path, enrollment_pin=enrollment_sha256,
                     enrollment=enrollment)
    expected = _record(enrollment)
    raw = wire(expected)
    target = _absolute(enrollment['user_stop_path'], 'foo_project_stop_path')
    # The protected enrollment is read again around the create-only operation;
    # a changed enrollment cannot redirect a stopped-state original.
    require(os.getresuid() == (0, 0, 0), 'foo_project_stop_root')
    with _protected_directory(target.parent, 0) as directory:
        require(_control_enrollment(enrollment_path, enrollment_sha256, binding, intent, projects)[1]
                == enrollment and authorize_local_control(wire(operator_intent)) == authenticated,
                'foo_project_stop_changed')
        prior = _read_record_at(directory, target.name, 0)
        if prior is None:
            created = _publish_at(directory, target.name, raw, 0)
        else:
            created = False
        saved = _read_record_at(directory, target.name, 0)
        require(saved == raw and decode(saved, limit=_LIMIT) == expected,
                'foo_project_stop_original')
        require(_control_enrollment(enrollment_path, enrollment_sha256, binding, intent, projects)[1]
                == enrollment and authorize_local_control(wire(operator_intent)) == authenticated,
                'foo_project_stop_changed')
    return ProjectStopEnrollment(target, digest(expected), created)
