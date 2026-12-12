"""Route normal Author evidence to its explicitly enrolled original owner.

Catalogue refresh can select a model inside an enrollment. It cannot install
these readers. Each provider owner supplies its candidate preparation and
independent historical proof; absence or refusal never falls back to Stock.
"""
from dataclasses import asdict, dataclass
from copy import deepcopy
import json

from .handoff_store import require
from .provider_pool import ProviderRoute
from .stokowski_foo_author_roster_site import FooAuthorSenderPorts, compose_foo_author_sender_ports
from .stokowski_foo_normal_candidate_reader import verify_existing_foo_author_provider
from .stokowski_trial_original import ORDINARY_FIELD, read_settlement
from .stokowski_writable_native_admission import WritableNativeAuthorAdmission


@dataclass(frozen=True)
class FooNormalAuthorOwner:
    sender_ports: FooAuthorSenderPorts
    read_author: object
    read_author_original: object
    prepare_candidate: object
    verify_provider: object


def openrouter_normal_author_owner(sender, *, read_author, read_author_original,
                                   prepare_candidate, verify_provider):
    """Join the existing OpenRouter sender to its enrolled evidence readers.

    These callbacks must come from the protected provider owner. In particular,
    the candidate preparer must authenticate its result and writable receipt;
    no Stock proof, synthetic checkpoint or catalogue entry substitutes for it.
    """
    from .stokowski_foo_openrouter_author_site import openrouter_author_roster_ports

    owner = FooNormalAuthorOwner(openrouter_author_roster_ports(sender), read_author,
                                read_author_original, prepare_candidate, verify_provider)
    _validate(owner)
    return owner


def _validate(owner):
    require(type(owner) is FooNormalAuthorOwner
            and type(owner.sender_ports) is FooAuthorSenderPorts
            and all(callable(getattr(owner, name)) for name in
                    ('read_author', 'read_author_original', 'prepare_candidate', 'verify_provider')),
            'foo_normal_author_owner_readers')
    compose_foo_author_sender_ports((owner.sender_ports,))
    enrollment = owner.sender_ports.enrollment
    require((enrollment.provider, enrollment.client, enrollment.repository, enrollment.roles)
            == ('openrouter', 'opencode', 'maldous/uif', frozenset({'author'})),
            'foo_normal_author_owner_enrollment')


def compose_normal_author_owners(*, stock, additional, publication, read_retained_admission):
    """Preserve Stock defaults; dispatch added owners only by retained identity."""
    require(type(additional) is tuple and callable(read_retained_admission),
            'foo_normal_author_owners')
    for owner in additional:
        _validate(owner)
    senders = (stock.sender_ports, *(owner.sender_ports for owner in additional))
    if not additional:
        return senders, stock.read_author, stock.read_author_original, stock.prepare_candidate, verify_existing_foo_author_provider
    _, resolve = compose_foo_author_sender_ports(senders)

    stock_owner = FooNormalAuthorOwner(stock.sender_ports, stock.read_author,
        stock.read_author_original, stock.prepare_candidate, verify_existing_foo_author_provider)
    owners = (stock_owner, *additional)

    def choose(admission, original):
        require(type(admission) is WritableNativeAuthorAdmission
                and type(original) is dict and original.get('disposition') in {'unresolved', 'complete'}
                and (original.get('issue_id'), original.get('identifier'), original.get('scope'),
                     original.get('workspace')) ==
                (admission.assignment.scope.key.issue_id, admission.issue_identifier,
                 admission.assignment.scope_sha256, str(admission.workspace)),
                'foo_normal_author_original_identity')
        intent = original.get('intent')
        require(type(intent) is dict and intent.get('role') == 'author',
                'foo_normal_author_original_intent')
        selector = original.get('receipt') if original['disposition'] == 'complete' else intent
        require(type(selector) is dict and all(selector.get(k) == v for k, v in intent.items()),
                'foo_normal_author_original_receipt')
        route = resolve(admission, selector)
        require(type(route) is ProviderRoute and intent.get('selected_route') ==
                {**asdict(route), 'roles': sorted(route.roles)}, 'foo_normal_author_original_route')
        matched = [owner for owner in owners if owner.sender_ports.enrollment.permits(route)]
        require(len(matched) == 1, 'foo_normal_author_original_owner')
        return matched[0]

    def retained(project, issue_id, scope, workspace):
        admission = read_retained_admission(project, issue_id, scope)
        require(admission is not None and admission.workspace == workspace,
                'foo_normal_author_retained_admission')
        original = deepcopy(read_settlement(publication, workspace).get(ORDINARY_FIELD))
        return admission, original, choose(admission, original)

    def unchanged(admission, original):
        require(read_retained_admission(admission.project, admission.assignment.scope.key.issue_id,
                                       admission.assignment.scope_sha256) == admission
                and read_settlement(publication, admission.workspace).get(ORDINARY_FIELD) == original,
                'foo_normal_author_original_changed')

    async def read_author(stage, review):
        admission, original, owner = retained('UIF', stage.issue_id, stage.scope_sha256, stage.workspace)
        require(json.loads(review.author_settlement_json).get(ORDINARY_FIELD) == original,
                'foo_normal_author_review_original')
        result = await owner.read_author(stage, review)
        unchanged(admission, original)
        return result

    async def read_author_original(request):
        binding = request.binding
        admission, original, owner = retained('UIF', binding.issue_id, binding.scope_sha256, request.workspace)
        require(original['disposition'] == 'complete', 'foo_normal_author_original_incomplete')
        await request.assert_current()
        result = await owner.read_author_original(request)
        await request.assert_current()
        unchanged(admission, original)
        return result

    async def prepare_candidate(native, issue, attempt, admission):
        original = deepcopy(read_settlement(publication, admission.workspace).get(ORDINARY_FIELD))
        owner = choose(admission, original)
        result = await owner.prepare_candidate(native, issue, attempt, admission)
        unchanged(admission, original)
        return result

    def verify_provider(route, stage, provider):
        matched = [owner for owner in owners if owner.sender_ports.enrollment.permits(route)]
        return (len(matched) == 1 and verify_existing_foo_author_provider(route, stage, provider) is True
                and matched[0].verify_provider(route, stage, provider) is True)

    return senders, read_author, read_author_original, prepare_candidate, verify_provider
