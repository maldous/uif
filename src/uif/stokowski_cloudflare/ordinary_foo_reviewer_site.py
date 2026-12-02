"""Fixed Foo composition for the enrolled independent reviewer listener.

This site intentionally does not adapt the historical ``ReviewLauncher``
receipt or its final-message/stdout parser.  The enrolled host binding must
instead supply the guarded runner's explicit authenticated decision callback
registration and its readback.  A successful guarded exit is only evidence
that may be checked by the callback's protected projection source; it cannot
become a reviewer decision here.
"""

from dataclasses import dataclass
from pathlib import Path

from ..effect_authority import AuthorityIdentity, pinned_sha
from ..handoff_store import require
from .ordinary_completion_recovery_transport import bind_native_completion_page_client
from .ordinary_owner_transport import OwnerEndpoint
from .ordinary_review_journal import ReviewCustody


def _path(value):
    require(isinstance(value, Path) and value.is_absolute() and value != Path('/')
            and '..' not in value.parts, 'ordinary_foo_reviewer_site_path')
    return value


@dataclass(frozen=True)
class FooReviewerMaterial:
    """Pinned non-secret reviewer facts from the installed host binding."""

    release_binding_sha256: str
    installation_sha256: str
    custody: ReviewCustody
    profile_sha256: str
    control_uid: int
    projects: tuple
    native_completion_endpoint: OwnerEndpoint
    # This is intentionally optional: the ordinary reviewer historically has
    # no Control wake channel.  A protected release record must opt in before
    # the retained-verdict notification exists at all.
    control_review_ready_endpoint: OwnerEndpoint | None = None
    resume_reserved_prefork: bool = False

    def __post_init__(self):
        release = pinned_sha(self.release_binding_sha256)
        installation = pinned_sha(self.installation_sha256)
        profile = pinned_sha(self.profile_sha256)
        require((release, installation, profile) == (
                    self.release_binding_sha256, self.installation_sha256,
                    self.profile_sha256)
                and type(self.custody) is ReviewCustody
                and type(self.control_uid) is int and self.control_uid >= 0
                and self.control_uid not in (self.custody.native_uid, self.custody.reviewer_uid)
                and type(self.projects) is tuple and bool(self.projects)
                and len(self.projects) == len(set(self.projects))
                and type(self.native_completion_endpoint) is OwnerEndpoint
                and self.native_completion_endpoint.uid == self.custody.native_uid
                and type(self.resume_reserved_prefork) is bool,
                'ordinary_foo_reviewer_site_material')
        require(self.control_review_ready_endpoint is None or (
                    type(self.control_review_ready_endpoint) is OwnerEndpoint
                    and self.control_review_ready_endpoint.uid == self.control_uid),
                'ordinary_foo_reviewer_site_control_wake')
        _path(self.custody.directory)


@dataclass(frozen=True)
class FooReviewerSources:
    """Existing guarded runner ports, supplied only by its enrolled host runtime.

    ``register_decision_callback`` and ``read_decision_callback`` are a pair:
    registration must mutate the real guarded runner's callback slot, while
    readback must return that slot.  The site checks object identity so a
    no-op registration, old verdict reader, log parser, or replacement closure
    cannot satisfy the launcher's authoring contract.
    """

    resolve_launch: object
    read_projection: object
    host_runner: object
    prepare_guarded: object
    resolve_current: object
    resource_check: object
    register_decision_callback: object
    read_decision_callback: object
    recover_guarded: object
    validate_prepared_scope: object = None
    # Absent for ordinary work.  If supplied, this is the one exact,
    # owner-proven retained-intent recovery, never a generic historical port.
    first_guarded_recovery: object = None
    observe_reserved_prefork: object = None
    resume_reserved_prefork: object = None

    def __post_init__(self):
        require(all(callable(value) for value in (
            self.resolve_launch, self.read_projection, self.prepare_guarded,
            self.resolve_current, self.resource_check,
            self.register_decision_callback, self.read_decision_callback,
            self.recover_guarded,
        )) and callable(getattr(self.host_runner, 'run', None))
                and callable(getattr(self.host_runner, 'provenance', None)),
                'ordinary_foo_reviewer_site_sources')


def build_reviewer_inputs(*, material, sources):
    """Return only fixed reviewer launch inputs from authenticated host ports."""
    require(type(material) is FooReviewerMaterial and type(sources) is FooReviewerSources,
            'ordinary_foo_reviewer_site_binding')
    require(not material.resume_reserved_prefork or (
        callable(sources.observe_reserved_prefork) and callable(sources.resume_reserved_prefork)
        and sources.first_guarded_recovery is None), 'ordinary_foo_reviewer_site_resume_binding')
    read_native = bind_native_completion_page_client(
        endpoint=material.native_completion_endpoint,
        owner_uid=material.custody.reviewer_uid,
        release_sha256=material.release_binding_sha256,
    )

    def install_decision_callback(author):
        require(callable(author), 'ordinary_foo_reviewer_site_decision_callback')
        # The host operation is registration only.  The second, independent
        # read is mandatory and exact: returning a former callback, a proxy,
        # a receipt observer, or nothing holds the listener before it binds.
        require(sources.register_decision_callback(author) is None,
                'ordinary_foo_reviewer_site_decision_register')
        require(sources.read_decision_callback() is author,
                'ordinary_foo_reviewer_site_decision_readback')
        return author

    on_retained_verdict = None
    if material.control_review_ready_endpoint is not None:
        # The transport is advisory only.  In particular, the received ACK is
        # not a reviewer decision, Control acceptance, or a settlement.  The
        # receiver still reads the retained exact verdict under its own
        # identity.  Importing this newly paired transport lazily preserves
        # byte-for-byte legacy role composition where the config omits it.
        from .ordinary_owner_transport import REVIEWER_DECISION_WAKE, settlement_wake_port

        wake = settlement_wake_port(
            endpoint=material.control_review_ready_endpoint,
            release_sha256=material.release_binding_sha256,
            kind=REVIEWER_DECISION_WAKE,
        )

        def on_retained_verdict(event):
            wake(event.signal)

    inputs = {
        'release_binding_sha256': material.release_binding_sha256,
        'installation_sha256': material.installation_sha256,
        'custody': material.custody,
        'profile_sha256': material.profile_sha256,
        'control_uid': material.control_uid,
        'projects': material.projects,
        'read_native': read_native,
        'resolve_launch': sources.resolve_launch,
        'read_projection': sources.read_projection,
        'install_decision_callback': install_decision_callback,
        'host_runner': sources.host_runner,
        'prepare_guarded': sources.prepare_guarded,
        'resolve_current': sources.resolve_current,
        'resource_check': sources.resource_check,
        'recover_guarded': sources.recover_guarded,
        'validate_prepared_scope': sources.validate_prepared_scope,
        'first_guarded_recovery': sources.first_guarded_recovery,
    }
    # Do not change the legacy site's kwargs at all.  The paired launcher
    # accepts this field only for an explicit protected opt-in.
    if on_retained_verdict is not None:
        inputs['on_retained_verdict'] = on_retained_verdict
    if material.resume_reserved_prefork:
        inputs['observe_reserved_prefork'] = sources.observe_reserved_prefork
        inputs['resume_reserved_prefork'] = sources.resume_reserved_prefork
    return inputs


def get_inputs(*, assembly, stop):
    """Get reviewer inputs from the fixed enrolled Foo host adapter.

    The adapter is installed and source-pinned by ``ordinary_role_launch``;
    it is not picked by a manifest, socket caller, or reviewer request.
    """
    del stop
    from .ordinary_foo_reviewer_host_binding import load_reviewer_host_binding

    material, sources = load_reviewer_host_binding(assembly=assembly)
    return build_reviewer_inputs(material=material, sources=sources)


def get_historical_recovery_inputs(*, assembly, stop):
    """Build the one-packet recovery listener from its fixed host binding.

    The recovery unit has its own root-pinned configuration and sockets.  It
    retains the ordinary reviewer's guarded decision path and can only expose
    the sealed historical packet selected by that binding.
    """
    del stop
    from .ordinary_foo_reviewer_host_binding import (
        load_historical_recovery_reviewer_host_binding,
    )

    material, sources = load_historical_recovery_reviewer_host_binding(assembly=assembly)
    return build_reviewer_inputs(material=material, sources=sources)
