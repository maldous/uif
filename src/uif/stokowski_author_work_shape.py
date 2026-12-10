"""Map independently approved Author work to existing roster capabilities.

Prepared worktree placement and writable path scope are not proof that a
request can be completed with a single bounded text edit. An enrolled owner
may attest that narrower work shape for one exact prepared attempt.
"""
from dataclasses import dataclass

from .native_model_adapter import Unavailable
from .stokowski_native_author_receipt import _approved_paths
from .stokowski_native_provider_runner import NativeStage


GENERAL_CODING = "author-general-coding"
BOUNDED_TEXT_EDIT = "author-bounded-single-text-edit"
AUTHOR_WORK_CAPABILITIES = frozenset({GENERAL_CODING, BOUNDED_TEXT_EDIT})


@dataclass(frozen=True)
class ApprovedAuthorWorkShape:
    """Value from the enrolled owner's independently verified work approval.

    The owner derives this value from reviewed approval, never issue prose
    or provider metadata. The bounded shape expressly names one approved
    existing text file; the sender still verifies the live file, grant and
    exact preimage before editing.
    """

    stage: NativeStage
    source_commit: str
    capability: str
    approved_paths: tuple[str, ...]
    existing_text_path: str | None = None


def author_requirements(stage, source_commit, approved):
    """Use conservative general coding unless exact narrow approval is proven."""
    general = frozenset({GENERAL_CODING})
    if (type(approved) is not ApprovedAuthorWorkShape
            or type(approved.stage) is not NativeStage or approved.stage != stage
            or approved.source_commit != source_commit
            or approved.capability != BOUNDED_TEXT_EDIT
            or type(approved.approved_paths) is not tuple
            or type(approved.existing_text_path) is not str
            or approved.approved_paths != (approved.existing_text_path,)):
        return general
    try:
        if _approved_paths(approved.approved_paths) != approved.approved_paths:
            return general
    except (Unavailable, TypeError, ValueError):
        return general
    return frozenset({BOUNDED_TEXT_EDIT})
