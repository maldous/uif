"""Create-only registration and fixed invocation for one Control bootstrap.

The existing enrolled owner supplies independently reviewed pins, protected
custody, and its existing transport. Registration does not contact authority.
This does not install credentials, start a service, or create a claim.
"""

from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path
import os

from ..effect_authority import AuthorityIdentity, pinned_sha, wire_seconds
from ..handoff_store import digest, require, wire
from ..quota_handoff import token
from .native_composition import (
    _handoff_directory, _publish_private_original, _retained_handoff_bytes,
)
from .ordinary_grant_caller import FirstOrdinaryGrant, FixedOrdinaryGrantCaller

_NAME = 'control-bootstrap.registration'
_LAUNCHER = 'control-bootstrap-launcher.py'
_LAUNCHER_LIMIT = 128 * 1024
_LIMIT = 16_384
_SCHEMA = 'uif.control-bootstrap-registration/1'


@dataclass(frozen=True)
class ControlBootstrapOriginal:
    """One exact reviewed new grant, installer and Control commissioning."""

    project: str
    epoch: int
    control: AuthorityIdentity
    installation_sha256: str
    launcher_sha256: str
    review_sha256: str
    grant: FirstOrdinaryGrant

    def __post_init__(self):
        token(self.project)
        require(wire_seconds(self.epoch) > 0, 'control_bootstrap_epoch')
        require(type(self.control) is AuthorityIdentity and type(self.grant) is FirstOrdinaryGrant
                and self.grant.worker_session != self.control.session_id,
                'control_bootstrap_control_and_worker')
        for pin in (self.installation_sha256, self.launcher_sha256, self.review_sha256):
            pinned_sha(pin)

    def bytes(self):
        return wire({'schema': _SCHEMA, **asdict(self)})


def _registration(directory, original, *, expected_sha256, launcher_bytes,
                  owner_uid, create):
    require(type(original) is ControlBootstrapOriginal, 'control_bootstrap_original')
    require(type(owner_uid) is int and owner_uid >= 0
            and os.getuid() == os.geteuid() == owner_uid, 'control_bootstrap_custody_role')
    require(type(launcher_bytes) is bytes and 0 < len(launcher_bytes) <= _LAUNCHER_LIMIT
            and sha256(launcher_bytes).hexdigest() == original.launcher_sha256,
            'control_bootstrap_launcher_changed')
    raw = original.bytes()
    require(0 < len(raw) <= _LIMIT and sha256(raw).hexdigest() == pinned_sha(expected_sha256),
            'control_bootstrap_review_pin_changed')
    with _handoff_directory(directory) as fd:
        if create:
            try:
                _publish_private_original(fd, _NAME, raw, prefix='.control-bootstrap-')
            except FileExistsError:
                pass  # Independently read and compare the installed original.
        require(_retained_handoff_bytes(fd, _NAME, _LIMIT) == raw,
                'control_bootstrap_registration_changed')
        if create:
            try:
                _publish_private_original(fd, _LAUNCHER, launcher_bytes, prefix='.control-launcher-')
            except FileExistsError:
                pass
        require(_retained_handoff_bytes(fd, _LAUNCHER, _LAUNCHER_LIMIT) == launcher_bytes,
                'control_bootstrap_installed_launcher_changed')
    return {'registration_sha256': expected_sha256,
            'launcher_sha256': original.launcher_sha256,
            'status': 'registered_not_granted'}


def register_control_bootstrap(directory, original, *, expected_sha256,
                               launcher_bytes, owner_uid):
    """Register one original and launcher in an existing private operation directory.

    The installer supplies the exact reviewed launcher bytes from protected
    custody. This routine never executes those bytes. A caller may not select owner, launcher or review pins from an
    issue payload. Existing private originals are compared, never replaced.
    """
    return _registration(Path(directory), original, expected_sha256=expected_sha256,
                         launcher_bytes=launcher_bytes, owner_uid=owner_uid, create=True)


class FixedControlBootstrap:
    """Bind the enrolled runtime to one protected registration and original."""

    def __init__(self, directory, original, transport, *, expected_sha256,
                 launcher_bytes, owner_uid):
        self._directory = Path(directory)
        self._original = original
        self._pins = dict(expected_sha256=expected_sha256, launcher_bytes=launcher_bytes,
                          owner_uid=owner_uid)
        self._read_registration()
        self._caller = FixedOrdinaryGrantCaller(transport, control_identity=original.control,
            installation_sha256=original.installation_sha256, original_directory=self._directory)

    def _read_registration(self):
        return _registration(self._directory, self._original, **self._pins, create=False)

    def verify(self):
        """Verify the exact registration and live enrollment without sending."""
        record = self._read_registration()
        o = self._original
        self._caller.verify_enrolled_project(o.project, o.grant.scope, o.grant.source, o.epoch)
        return {**record, 'status': 'verified_not_granted'}

    def grant(self):
        """Grant exactly the registered original; delegate replay safety."""
        self.verify()
        return self._caller(self._original.grant)

    def observe(self):
        """Read one retained grant only; never reserve or send it."""
        self._read_registration()
        grant = self._original.grant
        return self._caller.observe_retained(request_id=grant.request_id,
                                             expected_grant_sha256=digest(grant.body()['grant']))
