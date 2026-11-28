"""Pure preparation for the existing authenticated control review binding.

Call only after native settlement, source and original provider receipt checks.
This module neither authenticates evidence nor submits or advances a review.
The returned bytes contain hashes, never settlement/report/prompt payloads.
"""

from dataclasses import dataclass
from hashlib import sha256
import json

from ..effect_authority import pinned_sha
from ..handoff_store import decode, digest, require, wire
from ..quota_handoff import token


@dataclass(frozen=True)
class ReviewPreparation:
    """Immutable request snapshot; callers retain these exact original bytes."""

    request_bytes: bytes

    @property
    def request_id(self):
        return self.body()['request_id']

    @property
    def request_sha256(self):
        return sha256(self.request_bytes).hexdigest()

    def body(self):
        """Return a detached request object for the existing control transport."""
        return decode(self.request_bytes, limit=64_000)


def prepare_review_binding(*, record, current, author_operation,
                           author_receipt_sha256, checkpoint_bytes, final_prompt):
    """Freeze verified native inputs without creating a new retry identity.

    ``record`` is the completed investigation's prepared review candidate;
    ``checkpoint_bytes`` are the actual native BINDING file bytes. The caller
    supplies the finalized user prompt from native authorize, including the
    decoded checkpoint in its native insertion order. Current lease and author
    receipt authenticity must be checked by the existing authority caller.
    """
    # Detach mutable caller inputs before deriving either identity or body.
    record = decode(wire(record), limit=128_000)
    current = decode(wire(current))
    operation = decode(wire(author_operation))
    binding = decode(checkpoint_bytes, limit=64_000)
    require(checkpoint_bytes == (json.dumps(binding, sort_keys=True, indent=2) + '\n').encode(),
            'review_checkpoint_native_bytes')
    fence = current['fence']
    issue = fence['scope']['key']['issue_id']
    author, reviewer = record['review_of'], record['attempt']
    token(author)
    token(reviewer)
    token(operation['original_id'])
    pinned_sha(operation['payload_sha256'])
    pinned_sha(author_receipt_sha256)
    pinned_sha(record['scope_sha256'])
    require(operation.keys() == {'fence', 'original_id', 'payload_sha256'}
            and operation['fence'] == fence and author != reviewer,
            'review_author_operation_binding')
    require(binding.get('kind') == 'source-free' and binding.get('candidate') == issue
            and binding.get('issue_id') == issue
            and binding.get('state') == 'independent-review'
            and binding.get('scope_sha256') == record['scope_sha256']
            and type(binding.get('run')) is int and binding['run'] > 0
            and record.get('candidate_tree') is None
            and 'source_candidate_sha256' not in record,
            'review_source_free_checkpoint_binding')
    require(type(record.get('prompt')) is str and bool(record['prompt'].strip())
            and type(final_prompt) is str and bool(final_prompt.strip()),
            'review_prepared_prompt')
    candidate = {
        'kind': 'uif.native-review-candidate/1', 'issue_id': issue,
        'scope_sha256': record['scope_sha256'], 'source': fence['source'],
        'review_attempt_id': reviewer, 'author_attempt_id': author,
        'candidate_tree': None,
        'review_prompt_sha256': sha256(record['prompt'].encode()).hexdigest(),
    }
    request = {
        # Body changes keep the same ID so the receiver rejects conflicting
        # retries rather than accepting a second original for the same fence.
        'request_id': digest({'kind': 'uif.native-review-bind/1', 'fence': fence,
                              'review_attempt_id': reviewer}),
        'current': current, 'candidate': candidate, 'author_operation': operation,
        'author_receipt_sha256': author_receipt_sha256,
        'checkpoint_kind': 'source-free-binding/1',
        'checkpoint_receipt_sha256': sha256(checkpoint_bytes).hexdigest(),
        'send_prompt_sha256': sha256(final_prompt.encode()).hexdigest(),
    }
    return ReviewPreparation(wire(request))
