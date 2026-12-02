"""Fixed root-only composition for the commissioned assignment writer.

The writer has no authority credential and never invokes Control.  It reads
the protected standing approval snapshot and the one immutable, Control-owned
grant receipt for the already selected original, then lets the existing
file-only publisher perform its normal workspace and record checks.
"""

from dataclasses import asdict, dataclass
import os
from pathlib import Path

from ..effect_authority import AuthorityIdentity, pinned_sha
from ..handoff_store import digest, require, wire
from .ordinary_assignment_writer import _read_control_grant_receipt
from .ordinary_control_inputs import ApprovedPolicyHead, bind_snapshot_policy_reader
from .ordinary_provisioning_caller import ReviewedOrdinaryProvisioning
from .ordinary_role_assembly import EnrolledAssembly


def _path(value):
    require(isinstance(value, Path) and value.is_absolute() and value != Path('/')
            and '..' not in value.parts, 'ordinary_foo_writer_site_path')
    return value


@dataclass(frozen=True)
class FooWriterMaterial:
    release_binding_sha256: str
    installation_sha256: str
    control_uid: int
    workspace_uid: int
    identity: AuthorityIdentity
    control_identity: AuthorityIdentity
    workspace_roots: dict
    writer_journal_root: Path
    standing_policy_snapshot: Path
    baseline: ApprovedPolicyHead
    projects: tuple
    automatic_intake_epoch: int | None = None
    retained_release_sha256: str | None = None
    standing_withdrawals: dict | None = None

    def __post_init__(self):
        release, installation = (pinned_sha(self.release_binding_sha256),
                                 pinned_sha(self.installation_sha256))
        require((release, installation) == (self.release_binding_sha256, self.installation_sha256)
                and type(self.control_uid) is int and self.control_uid != 0
                and type(self.workspace_uid) is int and self.workspace_uid not in (0, self.control_uid)
                and type(self.identity) is AuthorityIdentity and type(self.control_identity) is AuthorityIdentity
                and type(self.baseline) is ApprovedPolicyHead and self.baseline.installation_sha256 == installation
                and type(self.projects) is tuple and bool(self.projects)
                and len(set(self.projects)) == len(self.projects)
                and set(self.workspace_roots) == set(self.projects), 'ordinary_foo_writer_site_material')
        _path(self.writer_journal_root)
        _path(self.standing_policy_snapshot)
        require(self.automatic_intake_epoch is None or (type(self.automatic_intake_epoch) is int
                and self.automatic_intake_epoch > 0), 'ordinary_foo_writer_standing_epoch')
        if self.retained_release_sha256 is not None:
            require(self.automatic_intake_epoch is not None, 'ordinary_foo_writer_standing_release')
            pinned_sha(self.retained_release_sha256)
        if self.standing_withdrawals:
            require(self.automatic_intake_epoch is not None, 'ordinary_foo_writer_standing_withdrawal')
        require(all(isinstance(root, Path) and _path(root) for root in self.workspace_roots.values()),
                'ordinary_foo_writer_site_material')


def build_writer_inputs(*, material):
    """Build only root's credential-free plan and receipt readers."""
    require(type(material) is FooWriterMaterial and os.getuid() == os.geteuid() == 0,
            'ordinary_foo_writer_site_role')
    approved = bind_snapshot_policy_reader(snapshot_path=material.standing_policy_snapshot,
        baseline=material.baseline, projects=material.projects)
    lookup_standing = None
    if material.automatic_intake_epoch is not None:
        from .ordinary_standing_intake import bind_standing_intake_reader

        lookup_standing = bind_standing_intake_reader(projects=material.projects,
            workspace_roots=material.workspace_roots, installation_sha256=material.installation_sha256,
            release_sha256=material.release_binding_sha256, coordinator_epoch=material.automatic_intake_epoch,
            worker_session=material.identity.session_id, journal_root=material.writer_journal_root,
            control_uid=material.control_uid, retained_release_sha256=material.retained_release_sha256,
            withdrawals=material.standing_withdrawals)

    def resolve_reviewed(hint):
        entry = approved(hint)
        if entry is None and lookup_standing is not None:
            entry = lookup_standing(hint)
        require(entry is not None and entry.installation_sha256 == material.installation_sha256,
                'ordinary_foo_writer_site_approval_absent')
        receipt = _read_control_grant_receipt(journal_root=material.writer_journal_root,
            control_uid=material.control_uid, control_identity=material.control_identity,
            installation_sha256=material.installation_sha256, original=entry.grant)
        reviewed = receipt['reviewed']
        require(type(reviewed) is dict and set(reviewed) == {
            'plan', 'grant', 'workspace', 'approved_sha256'
        } and receipt['hint'] == asdict(hint)
                and wire(reviewed['plan']) == wire(asdict(entry.plan))
                and reviewed['grant'] == entry.grant.body()
                and type(reviewed['workspace']) is dict,
                'ordinary_foo_writer_site_receipt_changed')
        result = ReviewedOrdinaryProvisioning(entry.plan, entry.grant, wire(reviewed['workspace']),
                                              pinned_sha(reviewed['approved_sha256']))
        result.verified()
        return result

    def observe_grant(original):
        receipt = _read_control_grant_receipt(journal_root=material.writer_journal_root,
            control_uid=material.control_uid, control_identity=material.control_identity,
            installation_sha256=material.installation_sha256, original=original)
        reviewed = receipt['reviewed']
        require(type(reviewed) is dict and reviewed.get('grant') == original.body()
                and receipt['grant_receipt'] == {'grant_sha256': digest(original.body()['grant'])},
                'ordinary_foo_writer_site_receipt_changed')
        return receipt['grant_receipt']

    return {'workspace_uid': material.workspace_uid, 'identity': material.identity,
            'workspace_roots': dict(material.workspace_roots),
            'resolve_reviewed': resolve_reviewed, 'observe_grant': observe_grant}


def get_inputs(*, assembly, stop):
    """Load only the independently pinned root writer host configuration."""
    del stop
    from .ordinary_foo_writer_host_binding import load_writer_host_binding
    material = load_writer_host_binding(assembly=assembly)
    return build_writer_inputs(material=material)
