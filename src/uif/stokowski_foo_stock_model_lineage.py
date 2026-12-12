"""Recover the exact enrolled per-model Author port after catalogue withdrawal."""
import asyncio
from dataclasses import asdict, dataclass
from hashlib import sha256
import json

from .native_model_adapter import Unavailable
from .provider_pool import ProviderRoute
from .stokowski_foo_author_roster_site import FooAuthorSenderPorts
from .stokowski_native_author_receipt import restore_native_author_receipt, verify_author_candidate
from .stokowski_native_git_publisher import ProtectedGitPublicationRequest, _snapshot, validated_git_publication_binding
from .stokowski_native_provider_runner import NativeReviewReservation, NativeStage
from .stokowski_native_stock_author import (
    StockNativeAuthorProof, retained_stock_author_proof, stock_author_proof_matches,
)
from .stokowski_trial_original import ORDINARY_FIELD, original_for_stage, read_settlement


@dataclass(frozen=True)
class PrivateStockAuthorModels:
    sender_ports: FooAuthorSenderPorts
    port_for_route: object
    routes: tuple[ProviderRoute, ...]


@dataclass(frozen=True)
class StockModelLineage:
    read_author: object
    read_author_original: object
    read_candidate: object
    prepare_candidate: object = None
    read_normal_candidate: object = None


def bind_stock_model_lineage(models, publication, *, composition=None):
    if type(models) is not PrivateStockAuthorModels:
        raise ValueError('Actual prepared private stock model owner required')

    def ports():
        return tuple(port for route in models.routes
                     if (port := models.port_for_route(route)) is not None)

    async def read_author(stage, review):
        if type(review) is not NativeReviewReservation or review.stage != stage or stage.role != 'review':
            return None
        await review.assert_current()
        try:
            record=json.loads(review.author_settlement_json)
            checkpoint=json.loads(review.checkpoint_json)
        except (ValueError,TypeError):
            return None
        matches=[]
        for port in ports():
            if await asyncio.to_thread(retained_stock_author_proof,record,port.route,stage,checkpoint):
                matches.append(port)
        await review.assert_current()
        return matches[0] if len(matches)==1 else None

    def original_port(stage):
        # The retained intent is only a selector. The existing original/proof
        # verifier below still authenticates its complete issue/source/route.
        # Trying each model would turn an expected route mismatch into a hold
        # before reaching the real second (or retired) model.
        settlement=read_settlement(publication,stage.workspace)
        retained=settlement.get(ORDINARY_FIELD) if type(settlement) is dict else None
        intent=retained.get('intent') if type(retained) is dict else None
        if type(intent) is not dict:
            raise Unavailable('Retained stock model original selector is unavailable')
        matches=[port for port in ports() if (port.route.route_id,port.route.client,port.route.model)==
                 (intent.get('route_id'),intent.get('client'),intent.get('model'))]
        if len(matches)!=1:
            raise Unavailable('Retained stock model route is absent or ambiguous')
        return matches[0]

    def accepted_original(port, stage, binding):
        original=original_for_stage(publication,stage,port.route,ordinary=True)
        if original is None:
            return None
        if original.get('disposition')!='complete' or original.get('run')!=binding.run:
            raise Unavailable('Completed stock model original is not retained')
        receipt=original['receipt']
        try:
            proof=StockNativeAuthorProof(**receipt['stock_author_proof'])
            encoded=receipt['author_workspace_receipt'].encode('ascii')
            writer=restore_native_author_receipt(encoded,route=port.route,
                operation=proof.invocation,session_id=proof.thread_id)
        except (KeyError,TypeError,ValueError):
            raise Unavailable('Retained stock model original proof is incomplete') from None
        if not stock_author_proof_matches(proof,port.route,stage,receipt['invocation'],receipt['session_id']):
            raise Unavailable('Retained stock model original differs from accepted candidate')
        verify_author_candidate(stage.workspace,stage,port.route,writer,asdict(binding))
        if original_for_stage(publication,stage,port.route,ordinary=True)!=original:
            raise Unavailable('Retained stock model original changed during observation')
        return original,encoded

    async def read_author_original(request):
        if type(request) is not ProtectedGitPublicationRequest:
            raise Unavailable('Current Native publication original required')
        await request.assert_current()
        _,binding,operation,record_sha=_snapshot(publication,request.workspace)
        if (binding,operation,record_sha)!=(request.binding,request.operation,request.record_sha256):
            raise Unavailable('Canonical publication original changed')
        stage=NativeStage(binding.issue_id,binding.issue,binding.state,'review',binding.run,0,
                          binding.scope_sha256,'plan',request.workspace)
        port=await asyncio.to_thread(original_port,stage)
        result=await asyncio.to_thread(accepted_original,port,stage,binding)
        await request.assert_current()
        if result is None:
            raise Unavailable('Stock model original is absent')
        original = result[0]
        author_pin = sha256(json.dumps(original,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        retained = StockNativeAuthorProof(**original["receipt"]["stock_author_proof"])
        if retained.writer_incarnation is None:
            return author_pin
        return author_pin, (dict(retained.writer_incarnation) |
            {key:getattr(retained,key) for key in
             ("account_sha256", "credential_epoch_sha256", "client_build_sha256")})

    def read_candidate(hint, admission):
        if (admission.assignment.scope.key.issue_id!=hint.issue_id
                or admission.assignment.scope_sha256!=hint.scope_sha256):
            raise Unavailable('Stock model candidate admission changed')
        record=publication.read(admission.workspace,publication.RECORD)
        binding=validated_git_publication_binding(record['binding'])
        if (binding.issue_id!=hint.issue_id or binding.issue!=admission.issue_identifier
                or binding.scope_sha256!=hint.scope_sha256
                or binding.repo!=admission.assignment.source.repository
                or binding.base!=admission.assignment.source.branch
                or binding.integration_baseline!=admission.assignment.source.base):
            raise Unavailable('Stock model candidate binding differs from its admission')
        stage=NativeStage(binding.issue_id,binding.issue,'independent-review','review',binding.run,0,
                          binding.scope_sha256,'plan',admission.workspace)
        result=accepted_original(original_port(stage),stage,binding)
        if result is None:
            raise Unavailable('Stock model candidate original is absent')
        from .stokowski_control_normal_delivery import NativeNormalDeliveryCandidate
        tree=publication.git(admission.workspace,'rev-parse',binding.candidate+'^{tree}')
        return NativeNormalDeliveryCandidate(binding,tree,admission.assignment.attempts[0],
            sha256(result[1]).hexdigest(),admission.workspace_directory)

    def read_normal(hint,admission):
        from types import SimpleNamespace
        from .stokowski_normal_candidate_checkpoint import read_normal_candidate
        port=original_port(SimpleNamespace(workspace=admission.workspace))
        return read_normal_candidate(publication=publication,port=port,hint=hint,admission=admission)

    async def prepare_candidate(owner,issue,attempt,admission):
        from types import SimpleNamespace
        from .stokowski_normal_candidate_checkpoint import prepare_normal_author_candidate
        if composition is None:raise Unavailable('Native candidate composition is not enrolled')
        port=original_port(SimpleNamespace(workspace=admission.workspace))
        return await prepare_normal_author_candidate(composition=composition,publication=publication,
            port=port,owner=owner,issue=issue,attempt=attempt,admission=admission)

    return StockModelLineage(read_author,read_author_original,read_candidate,prepare_candidate,read_normal)
