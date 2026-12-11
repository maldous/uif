"""Read the original Author checkpoint for the normal Native-to-Control handoff."""
from hashlib import sha256

from .handoff_store import decode, digest, require
from .provider_pool import ProviderRoute
from .stokowski_author_terminal_proof import _read_original
from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from .stokowski_control_normal_delivery import NativeNormalDeliveryCandidate
from .stokowski_native_author_receipt import restore_native_author_receipt, verify_author_candidate
from .stokowski_native_git_publisher import validated_git_publication_binding
from .stokowski_native_provider_runner import NativeStage
from .stokowski_trial_original import original_for_stage
from .stokowski_writable_native_admission import WritableNativeAuthorAdmission


def bind_foo_normal_candidate_observer(*, publication, read_current_admission, read_retained_admission,
                                      read_author_receipt, resolve_terminal_route, verify_provider):
    """Read the enrolled original only; provider send and checkpoint prep are not available here."""
    require(all(callable(fn) for fn in (read_current_admission, read_retained_admission,
                                      read_author_receipt, resolve_terminal_route, verify_provider)),
            'foo_normal_candidate_observer')
    limit = 256 * 1024

    def observe(hint):
        require(type(hint) is OrdinaryAdmissionCandidate and hint.project == 'UIF',
                'foo_normal_candidate_locator')
        locator = (hint.project, hint.issue_id, hint.scope_sha256)
        # Recovery evidence wins. An error in retained custody is not a reason
        # to pick a new approved head. Only an explicit absence allows fallback.
        admission = read_retained_admission(*locator)
        if admission is None:
            admission = read_current_admission(*locator)
        require(type(admission) is WritableNativeAuthorAdmission
                and (admission.project, admission.assignment.scope.key.issue_id,
                     admission.assignment.scope_sha256) == locator, 'foo_normal_candidate_admission')
        work = admission.workspace
        binding = publication.read(work, publication.BINDING)
        parsed = validated_git_publication_binding(binding)
        require((parsed.issue_id, parsed.issue, parsed.scope_sha256, parsed.integration_baseline)
                == (hint.issue_id, admission.issue_identifier, hint.scope_sha256,
                    admission.assignment.source.base), 'foo_normal_candidate_binding')
        stage = NativeStage(parsed.issue_id, parsed.issue, 'independent-review', 'review',
                            parsed.run, 0, parsed.scope_sha256, 'plan', work)
        provider = read_author_receipt(admission)
        require(type(provider) is dict and type(provider.get('author_workspace_receipt')) is str,
                'foo_normal_candidate_provider_receipt')
        route = resolve_terminal_route(admission, provider)
        assignment = admission.assignment
        require(type(route) is ProviderRoute and route.roles == frozenset({'author'})
                and (route.repository, route.project_id, route.workspace_id)
                == (assignment.source.repository, assignment.scope.key.project_id, assignment.scope.key.workspace_id),
                'foo_normal_candidate_enrolled_route')
        original = original_for_stage(publication, stage, route, ordinary=True)
        require(type(original) is dict and original.get('disposition') in {'complete', 'unresolved'}
                and all(provider.get(k) == v for k, v in original['intent'].items())
                and (original['disposition'] != 'complete' or original.get('receipt') == provider)
                and verify_provider(route, stage, provider) is True, 'foo_normal_candidate_original')
        raw = provider['author_workspace_receipt'].encode('ascii')
        key = sha256(raw).hexdigest()

        def read_saved():
            return _read_original(work, admission.workspace_directory, key + '.normal-candidate')

        saved_raw = read_saved()
        saved = decode(saved_raw, limit=limit)
        identity = {key: original[key] for key in ('issue_id', 'identifier', 'workspace', 'scope', 'run',
                                                   'attempt', 'intent')}
        require(saved['binding'] == binding and saved['provider'] == provider
                and saved['intent']['original_sha256'] == digest(identity)
                and saved['intent']['provider_sha256'] == digest(provider), 'foo_normal_candidate_checkpoint')
        receipt = restore_native_author_receipt(raw, route=route,
            operation=provider['invocation'], session_id=provider['session_id'])
        require(receipt.workspace_directory == admission.workspace_directory,
                'foo_normal_candidate_workspace')
        verify_author_candidate(work, stage, route, receipt, binding)
        tree = publication.git(work, 'rev-parse', parsed.candidate + '^{tree}')
        require(type(tree) is str and len(tree) == 40 and all(c in '0123456789abcdef' for c in tree)
                and publication.read(work, publication.BINDING) == binding and read_saved() == saved_raw,
                'foo_normal_candidate_checkpoint_changed')
        return NativeNormalDeliveryCandidate(parsed, tree, assignment.attempts[0], key,
                                             admission.workspace_directory)

    return observe

def bind_foo_enrolled_normal_candidate_site(*, publication, author_inputs, read_author_receipt,
                                            verify_provider):
    """Return a pinned Native site using the same Author owners as dispatch."""
    from .stokowski_cloudflare.ordinary_foo_native_site import get_inputs
    from .stokowski_foo_author_roster_site import compose_foo_author_sender_ports

    require(type(author_inputs) is dict and {'senders', 'read_control_decision',
            'read_retained_control_decision'} <= author_inputs.keys(),
            'foo_normal_candidate_site_author_inputs')
    _, route_for = compose_foo_author_sender_ports(author_inputs['senders'])
    observer = bind_foo_normal_candidate_observer(publication=publication,
        read_current_admission=author_inputs['read_control_decision'],
        read_retained_admission=author_inputs['read_retained_control_decision'],
        read_author_receipt=read_author_receipt, resolve_terminal_route=route_for,
        verify_provider=verify_provider)

    def selected(*, assembly, stop, composition):
        return get_inputs(assembly=assembly, stop=stop, composition=composition,
                          observe_delivery_candidate=observer)

    return selected
