"""Role-local maintenance entry points for one retained stopped-Author original."""

from dataclasses import asdict
from pathlib import Path

from .effect_authority import Completion, pinned_sha
from .handoff_store import digest, require
from .quota_handoff import token
from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from .stokowski_cloudflare.ordinary_foo_control_site import bind_stopped_author_owner as bind_control
from .stokowski_cloudflare.ordinary_foo_native_site import bind_stopped_author_owner as bind_native
from .stokowski_cloudflare.ordinary_role_assembly import EnrolledAssembly
from .stokowski_cloudflare.remote_authority import protected_record

_SCHEMA = "uif.foo-stopped-author-maintenance-original/1"


def _target(assembly, path, sha256):
    require(type(assembly) is EnrolledAssembly and isinstance(path, Path)
            and path.is_absolute(), 'foo_stopped_author_target_binding')
    row = protected_record(path)
    require(type(row) is dict and set(row) == {'schema', 'installation_sha256', 'release_sha256',
            'hint', 'attempt_id', 'claim_request_id', 'admission_original_sha256', 'fence_sha256'}
            and row['schema'] == _SCHEMA and digest(row) == pinned_sha(sha256)
            and (row['installation_sha256'], row['release_sha256']) ==
                (assembly.installation_sha256, assembly.release_sha256)
            and type(row['hint']) is dict and set(row['hint']) == {'project', 'issue_id', 'scope_sha256'},
            'foo_stopped_author_target_pin')
    return (OrdinaryAdmissionCandidate(**row['hint']), token(row['attempt_id']),
            pinned_sha(row['claim_request_id']), pinned_sha(row['admission_original_sha256']),
            pinned_sha(row['fence_sha256']))


def run_foo_stopped_author_control(*, assembly, target_path, target_sha256, binding,
                                   read_retained_plan, read_native_no_start, workspace_observer,
                                   read_quiescence, clock):
    """Execute or reconcile Control's original under the fixed owner profile."""
    hint, attempt, request, admission, fence = _target(assembly, target_path, target_sha256)
    attest = bind_control(assembly=assembly, binding=binding, read_retained_plan=read_retained_plan,
        read_native_no_start=read_native_no_start, workspace_observer=workspace_observer,
        read_quiescence=read_quiescence, clock=clock, expected_fence_sha256=fence)
    return attest(hint, attempt, request, admission)


def run_foo_stopped_author_native(*, assembly, target_path, target_sha256, material, composition,
                                  read_enrolled_disposition):
    """Release only the same retained original and return Authority readback."""
    hint, attempt, request, admission, fence = _target(assembly, target_path, target_sha256)
    require(callable(read_enrolled_disposition), 'foo_stopped_author_disposition_reader')

    def observe():
        value = read_enrolled_disposition(hint, attempt, request, admission)
        require(type(value) is Completion and value.accepted is False
                and digest(asdict(value.fence)) == fence, 'foo_stopped_author_disposition_target')
        return value

    release = bind_native(assembly=assembly, material=material, composition=composition,
                          observe_disposition=observe)
    return release()


def run_foo_stopped_author_control_from_enrollment(*, assembly, target_path, target_sha256,
        binding, read_retained_plan, evidence_directory, enrollment_sha256, clock):
    """Feed Control the exact protected observations already enrolled at Authority."""
    from .stokowski_foo_stopped_author_evidence import bind_foo_stopped_author_evidence

    no_start, observer, quiet = bind_foo_stopped_author_evidence(directory=evidence_directory,
        enrollment_sha256=enrollment_sha256, installation_sha256=binding.installation_sha256,
        control_session=binding.control_identity.session_id, native_session=binding.identity.session_id)
    return run_foo_stopped_author_control(assembly=assembly, target_path=target_path,
        target_sha256=target_sha256, binding=binding, read_retained_plan=read_retained_plan,
        read_native_no_start=no_start, workspace_observer=observer, read_quiescence=quiet, clock=clock)
