#!/usr/bin/env python3
"""Render a proposed Foo Control/Native packet from an enrolled Assess receipt.

The operator must supply an independently verified retained original digest and
the current lease readback. This emits a proposal, not a grant or attestation.
No transport, filesystem mutation, review dispatch, or tracker effect occurs.
"""
import argparse
from hashlib import sha256
from pathlib import Path

from uif.handoff_store import decode, digest, require, wire

LIMIT = 512 * 1024


def render(raw, original_sha256, lease):
    require(sha256(raw).hexdigest() == original_sha256, 'assess_original_changed')
    result = decode(raw, limit=LIMIT)
    require(type(result) is dict and result.keys() == {
        'schema', 'control_request', 'intent', 'provider_receipt', 'result_text'
    } and result['schema'] == 'uif.assess-only-result/1' and wire(result) == raw,
        'assess_original_shape')
    request = result['control_request']
    require(type(request) is dict and request.keys() == {
        'request_id', 'fence', 'attempt_id', 'claim_request_id', 'grant_sha256',
        'run', 'intent_sha256', 'result_sha256'
    }, 'assess_control_request')
    unsigned = {k: v for k, v in request.items() if k != 'request_id'}
    fence = request['fence']
    scope = fence['scope']
    require(scope['repository_id'] == '1447590493'
            and scope['key']['project_id'] == 'ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0'
            and fence['source']['repository'] == 'maldous/uif'
            and fence['source']['branch'] == 'develop'
            and lease['fence'] == fence
            and request['request_id'] == digest({'schema': 'uif.assess-only-attestation/1', **unsigned}),
            'assess_original_scope')
    intent, receipt, text = result['intent'], result['provider_receipt'], result['result_text']
    require(type(intent) is dict and intent.get('role') == 'assess'
            and type(receipt) is dict and bool(receipt.get('session_id'))
            and receipt == dict(intent, session_id=receipt['session_id'])
            and type(text) is str and bool(text)
            and request['intent_sha256'] == digest(intent)
            and request['result_sha256'] == sha256(text.encode('utf-8')).hexdigest(),
            'assess_original_provider_evidence')
    fact = {'schema': 'uif.assess-only-no-write-completion/1',
            **{key: request[key] for key in ('fence', 'attempt_id', 'run', 'intent_sha256', 'result_sha256')},
            'report': {'kind': 'suppressed'}}
    return {'schema': 'uif.foo-engineering-settlement-binding/2', 'lease': lease,
            'completion': {'fence': fence, 'accepted': True, 'receipt_sha256': digest(fact)},
            'attestation': request, 'attestation_sha256': digest(request)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('retained_result', type=Path)
    parser.add_argument('verified_result_sha256')
    parser.add_argument('current_lease', type=Path)
    args = parser.parse_args()
    with args.retained_result.open('rb') as stream:
        raw = stream.read(LIMIT + 1)
    with args.current_lease.open('rb') as stream:
        lease = decode(stream.read(4097), limit=4096)
    print(wire(render(raw, args.verified_result_sha256, lease)).decode('utf-8'))


if __name__ == '__main__':
    main()
