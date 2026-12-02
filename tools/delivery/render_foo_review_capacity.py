"""Render the one qualified readonly-develop Symphony capacity variant.

This is an offline byte transformer.  It accepts only the independently
enrolled legacy module hash and changes one exact source-identity guard.
"""
from hashlib import sha256


TRUSTED_LEGACY_SHA256 = "db72ff2b7b1afb01250c7f9060fdcd26b6dcca667ad2aa688784e085d84ae7e8"
_OLD = ("if not valid_branch(binding['branch']) or not "
        "re.fullmatch(r'[0-9a-f]{40}',str(binding['head'])):"
        "raise AdmissionError('invalid_source_identity')")
_NEW = ("if not ((valid_branch(binding['branch']) or "
        "(readonly and binding['branch'] == 'develop')) and "
        "re.fullmatch(r'[0-9a-f]{40}',str(binding['head']))):"
        "raise AdmissionError('invalid_source_identity')")


def _replace_guard(raw):
    """Replace exactly the reviewed identity predicate and nothing else."""
    if not isinstance(raw, bytes):
        raise ValueError("capacity_bytes")
    if raw.count(_OLD.encode()) != 1:
        raise ValueError("capacity_guard")
    rendered = raw.replace(_OLD.encode(), _NEW.encode())
    if rendered.count(_NEW.encode()) != 1 or rendered.count(_OLD.encode()) != 0:
        raise ValueError("capacity_guard")
    return rendered


def render_review_capacity(raw: bytes, *, expected_sha256: str) -> bytes:
    """Return the qualified readonly-only develop variant of one legacy module."""
    if expected_sha256 != TRUSTED_LEGACY_SHA256:
        raise ValueError("capacity_pin")
    if sha256(raw).hexdigest() != expected_sha256:
        raise ValueError("capacity_pin")
    return _replace_guard(raw)
