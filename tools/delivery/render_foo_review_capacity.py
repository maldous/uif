"""Render the Foo read-only review variants from the enrolled capacity module."""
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


# Core's protected publication.checkpoint sets branch from the Linear identifier
# and uuid4().hex. Its bytes come from the current NativeReviewReservation.
_ADMIT = "    def admit(self,task_id,binding,provider,host):"
_CORE_ADMIT = """    @staticmethod
    def _core_review_branch(task_id, binding, checkpoint_json):
        if (type(checkpoint_json) is not bytes or not 0 < len(checkpoint_json) <= 131072
                or hashlib.sha256(checkpoint_json).hexdigest() != binding.get('source_sha256')
                or binding.get('mode') != 'native-review-read-only'
                or binding.get('owner') != 'ordinary-reviewer' or binding.get('write_roots') != []
                or len(binding['read_roots']) != 1
                or not re.fullmatch(r'ordinary-review-[0-9a-f]{64}', task_id)):
            return False
        try:
            checkpoint = json.loads(checkpoint_json)
        except (ValueError, RecursionError):
            return False
        if type(checkpoint) is not dict:
            return False
        issue = checkpoint.get('issue')
        if (type(issue) is not str or not re.fullmatch(r'UIF-[1-9][0-9]*', issue)
                or checkpoint.get('repo') != 'maldous/uif' or checkpoint.get('kind') != 'git'
                or checkpoint.get('state') != 'independent-review'
                or checkpoint.get('candidate') != binding['head']
                or checkpoint.get('branch') != binding['branch'] or type(binding['branch']) is not str):
            return False
        prefix = 'stokowski/' + issue.lower() + '/'
        return re.fullmatch(re.escape(prefix) + r'[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15}',
                            binding['branch']) is not None

    def admit(self,task_id,binding,provider,host,*,core_checkpoint_json=None):"""

_CORE_IDENTITY = """source_branch = (self._core_review_branch(task_id, binding, core_checkpoint_json)
                         if core_checkpoint_json is not None else
                         valid_branch(binding['branch']) or (readonly and binding['branch'] == 'develop'))
        if not source_branch or not re.fullmatch(r'[0-9a-f]{40}',str(binding['head'])):raise AdmissionError('invalid_source_identity')"""


def render_core_review_capacity(raw: bytes, *, expected_sha256: str) -> bytes:
    """Retain old admission, adding exact Core-checkpoint input for Native review."""
    legacy = render_review_capacity(raw, expected_sha256=expected_sha256)
    if legacy.count(_ADMIT.encode()) != 1:
        raise ValueError("capacity_admit")
    return legacy.replace(_ADMIT.encode(), _CORE_ADMIT.encode()).replace(
        _NEW.encode(), _CORE_IDENTITY.encode(),
    )
