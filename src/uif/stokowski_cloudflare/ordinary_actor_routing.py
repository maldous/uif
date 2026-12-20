"""Pinned actor selection for a *new* ordinary authority grant.

This maps protected operator policy to authenticated peer session IDs.  It is
deliberately upstream of ``FirstOrdinaryGrant``: an existing grant/lease is
never rewritten merely because the default actor policy changes.
"""
from dataclasses import asdict, dataclass

from ..effect_authority import AuthorityIdentity, Scope, SourcePin, pinned_sha
from ..handoff_store import digest, require
from ..quota_handoff import token
from .ordinary_grant_caller import MorganDispatch


_CHOICES = frozenset({'foo', 'morgan', 'both', 'neither'})


@dataclass(frozen=True)
class OrdinaryActorSessions:
    """Two independently enrolled authority peers in one exact realm."""

    native: AuthorityIdentity
    morgan: AuthorityIdentity

    def __post_init__(self):
        require(type(self.native) is AuthorityIdentity and type(self.morgan) is AuthorityIdentity
                and self.native.session_id != self.morgan.session_id
                and (self.native.authority_id, self.native.deployment_sha256, self.native.policy_sha256)
                == (self.morgan.authority_id, self.morgan.deployment_sha256, self.morgan.policy_sha256),
                'ordinary_actor_sessions')


@dataclass(frozen=True)
class OrdinaryNewGrantRoute:
    """A canonical session selection for an unissued grant, or no grant."""

    primary_session: str | None
    worker_sessions: tuple[str, ...]
    morgan_dispatch: MorganDispatch | None = None

    def __post_init__(self):
        require(type(self.worker_sessions) is tuple and len(self.worker_sessions) <= 2
                and len(set(self.worker_sessions)) == len(self.worker_sessions)
                and all(type(value) is str and token(value) == value for value in self.worker_sessions)
                and ((self.primary_session is None and not self.worker_sessions)
                     or (type(self.primary_session) is str
                         and self.primary_session in self.worker_sessions))
                and (self.morgan_dispatch is None
                     or (type(self.morgan_dispatch) is MorganDispatch
                         and self.morgan_dispatch.session_id in self.worker_sessions)),
                'ordinary_actor_route')


class OrdinaryProjectActorRouting:
    """Resolve a root-pinned project policy without mutating authority state."""

    def __init__(self, *, projects, choices, sessions, revision_sha256):
        enabled = frozenset(token(project) for project in projects)
        require(bool(enabled) and type(choices) is dict and set(choices) == enabled
                and type(sessions) is OrdinaryActorSessions
                and all(type(choice) is str and choice in _CHOICES for choice in choices.values()),
                'ordinary_actor_routing')
        self._choices = dict(choices)
        self._sessions = sessions
        self._revision_sha256 = pinned_sha(revision_sha256)

    def for_new_grant(self, project, *, scope, source, reconstruction_sha256, attempt_id,
                      existing_grant_sha256=None):
        """Return only a fresh grant route; a known existing grant stays fenced.

        The caller supplies the exact authority grant readback when one exists.
        A policy change therefore cannot become an issue-level lease transfer
        or an implicit grant CAS update.
        """
        project = token(project)
        require(project in self._choices, 'ordinary_actor_route_project')
        require(existing_grant_sha256 is None, 'ordinary_actor_route_existing_grant')
        require(type(scope) is Scope and type(source) is SourcePin,
                'ordinary_actor_route_grant')
        pinned_sha(reconstruction_sha256)
        token(attempt_id)
        choice = self._choices[project]
        native, morgan = self._sessions.native.session_id, self._sessions.morgan.session_id
        if choice == 'neither':
            return OrdinaryNewGrantRoute(None, ())
        selected = ((native,) if choice == 'foo' else (morgan,) if choice == 'morgan'
                    else tuple(sorted((native, morgan))))
        # Foo remains the preferred first issuer in the dual route.  The
        # session set, rather than this preference, is the authority boundary.
        primary = native if choice in {'foo', 'both'} else morgan
        dispatch = (MorganDispatch(digest({
            'kind': 'uif.ordinary-morgan-dispatch/1', 'actor_routing_revision': self._revision_sha256,
            'project': project, 'scope': asdict(scope), 'source': asdict(source),
            'reconstruction_sha256': reconstruction_sha256, 'attempt_id': attempt_id,
        }), morgan) if choice in {'morgan', 'both'} else None)
        return OrdinaryNewGrantRoute(primary, selected, dispatch)


def bind_ordinary_project_actor_routing(*, projects, choices, native_identity, morgan_identity,
                                        revision_sha256):
    """Build a metadata-only resolver from already authenticated enrollments."""
    return OrdinaryProjectActorRouting(
        projects=projects, choices=choices,
        sessions=OrdinaryActorSessions(native_identity, morgan_identity),
        revision_sha256=revision_sha256)
