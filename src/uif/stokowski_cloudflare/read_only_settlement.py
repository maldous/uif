"""Original-bound no-write completion for an ordinary native Stock Codex result."""
from dataclasses import asdict
from hashlib import sha256

from ..effect_authority import Completion, pinned_sha
from ..handoff_store import decode, digest, require, wire


def verified_native_result(intent_raw, result_raw, fence, attempt_id, original_id, result_text):
    """Bind independently reviewed bytes to this exact retained successful turn."""
    intent = decode(intent_raw, limit=8192)
    result = decode(result_raw, limit=256 * 1024)
    require(intent_raw == wire(intent) and result_raw == wire(result)
            and type(intent) is dict and type(result) is dict
            and intent.get('schema') == 'uif.native-codex-intent/1'
            and intent.get('fence') == asdict(fence)
            and intent.get('attempt_id') == attempt_id and intent.get('original_id') == original_id
            and type(intent.get('route')) is dict and intent['route'].get('kind') == 'stock-codex'
            and result.keys() == {'schema', 'intent_sha256', 'status', 'result_text'}
            and result['schema'] == 'uif.native-codex-result/1'
            and result['intent_sha256'] == sha256(intent_raw).hexdigest()
            and result['status'] == 'succeeded' and type(result_text) is str and bool(result_text.strip())
            and result['result_text'] == result_text,
            'authority_read_only_original_result')
    return result['intent_sha256'], sha256(result_raw).hexdigest()


def completion_digest(*, fence, attempt_id, run, intent_sha256, result_sha256, report_disposition):
    """The enrolled Control review attests this fact via the existing completion route."""
    require(type(run) is int and run > 0, 'authority_read_only_run')
    if report_disposition != {'kind': 'suppressed'}:
        require(type(report_disposition) is dict
                and report_disposition.keys() == {'kind', 'operation_sha256'}
                and report_disposition['kind'] == 'exact-original-absent',
                'authority_read_only_report_disposition')
        pinned_sha(report_disposition['operation_sha256'])
    return digest({'schema': 'uif.stock-codex-no-write-completion/1', 'fence': asdict(fence),
                   'attempt_id': attempt_id, 'run': run, 'intent_sha256': pinned_sha(intent_sha256),
                   'result_sha256': pinned_sha(result_sha256), 'report': report_disposition})


def accepted_completion(raw, fence, expected):
    return type(raw) is dict and raw == asdict(Completion(fence, True, expected)) and raw['accepted'] is True
