"""Sanitized installed candidate inventory; never a route or provider reader.

The reviewed Windmill inventory identifies candidate families, not current
credentials, models, quota, free entitlement or dispatch permission. Runtime
construction performs no inventory access, login, catalogue read or inference.
"""
from .provider_discovery import MetadataAdapter

# Nonsecret source provenance only. No Windmill variable/resource references are
# copied into the normal runtime or its journal. The 21 resource records
# (17 deployed, four draft) were also corroborated by a metadata-only owner
# inventory read; this projection makes no claim about their current values.
INVENTORY_SOURCE = 'config/windmill/observed-2026-11-09.json'
INVENTORY_SHA256 = '01f511a3061cfa690394ed8fde7c374650e65f7e1a51ef6571961344c7523c76'
FAMILIES = (
    ('zai', 1), ('together', 1), ('sambanova', 1), ('openrouter', 1), ('openai', 1),
    ('nvidia', 1), ('nous', 1), ('mistral', 1), ('huggingface', 2), ('groq', 1),
    ('github_models', 1), ('gemini', 1), ('fireworks', 1), ('deepseek', 1),
    ('cohere', 1), ('cerebras', 1), ('codebuff', 3), ('ollama', 1),
)
GLM_MODEL = '@cf/zai-org/glm-4.7-flash'


def _describe(provider, references):
    def describe(_evidence, *, now):
        return {
            'provider': provider, 'client': 'unmounted', 'model': None,
            'capabilities': None, 'capabilities_state': 'unknown', 'funding': 'unverified',
            'inventory_source': INVENTORY_SOURCE, 'inventory_sha256': INVENTORY_SHA256,
            'inventory_reference_count': references,
            'inventory_resource_state': 'draft' if provider in ('codebuff', 'ollama') else 'deployed',
            'metadata_state': 'unavailable', 'account_observation': None,
            'dispatch_hold': 'sender-quota-and-entitlement-unverified',
        }
    return describe


def _describe_glm(_evidence, *, now):
    return {
        'provider': 'cloudflare', 'client': 'workers-ai', 'model': GLM_MODEL,
        'capabilities': ('reasoning', 'function-calling'), 'capabilities_state': 'documented',
        'model_source': 'https://developers.cloudflare.com/workers-ai/models/glm-4.7-flash/',
        'funding': 'free-allocation-candidate', 'metadata_state': 'unavailable',
        'account_observation': None, 'dispatch_hold': 'sender-quota-and-entitlement-unverified',
    }


def join_candidate_diagnostics(existing, adapters=()):
    """Append reviewed descriptors, preserving mounted evidence and its IDs.

    These entries have no read/project/send function. Only separately installed
    Adapter instances participate in selection. A mounted exact GLM route owns
    its own diagnostic row rather than acquiring a duplicate unmounted row.
    """
    keys = {item.route_id for item in existing} | {item.route.route_id for item in adapters}
    result = list(existing)
    candidates = tuple(MetadataAdapter('candidate-' + provider.replace('_', '-'), None,
                                       _describe(provider, references))
                       for provider, references in FAMILIES)
    mounted_glm = any(item.route.provider == 'cloudflare' and item.route.client == 'workers-ai'
                      and item.route.model == GLM_MODEL for item in adapters)
    if not mounted_glm:
        candidates += (MetadataAdapter('workers-ai-glm-4-7-flash', None, _describe_glm),)
    for candidate in candidates:
        if candidate.route_id not in keys:
            result.append(candidate)
            keys.add(candidate.route_id)
    return tuple(result)


def diagnostic_status(roster):
    """Bounded nonsecret log projection; exclude account/quota observations."""
    def label(value):
        if type(value) is not str or not 0 < len(value) <= 192 or any(
                ord(character) < 32 or ord(character) == 127 for character in value):
            return 'unknown'
        return value
    return tuple(tuple(label(row.get(field)) for field in
                       ('route_id', 'reader_status', 'metadata_state', 'dispatch_hold'))
                 for row in roster['metadata_candidates'])
