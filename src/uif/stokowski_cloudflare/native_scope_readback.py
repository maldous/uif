"""Read one owner-bound issue through the installed native Linear reader.

The owner supplies the exact scope and a read method from the enrolled runtime.
This adapter does not authenticate a transport, admit work, or grant a claim.
"""

from dataclasses import dataclass
import re

from ..effect_authority import Scope, pinned_sha
from ..handoff_store import require


@dataclass(frozen=True)
class NativeScopeReadback:
    """A zero-argument callable; request data cannot choose a different issue."""

    scope: Scope
    issue_identifier: str
    project_slug: str
    fetch_issue: object

    def __post_init__(self):
        require(type(self.scope) is Scope
                and type(self.issue_identifier) is str
                and re.fullmatch(r'[A-Z][A-Z0-9]*-[1-9][0-9]*', self.issue_identifier)
                and type(self.project_slug) is str
                and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,127}', self.project_slug)
                and callable(self.fetch_issue), 'native_scope_binding')

    async def __call__(self):
        from stokowski.publication import scope as publication_scope

        issue_id = self.scope.key.issue_id
        issue = await self.fetch_issue(issue_id, self.project_slug)
        require(issue is not None and getattr(issue, 'id', None) == issue_id
                and getattr(issue, 'identifier', None) == self.issue_identifier,
                'native_scope_issue_mismatch')
        return {
            'issue_id': issue_id,
            'identifier': self.issue_identifier,
            'scope_sha256': pinned_sha(publication_scope(issue)),
        }
