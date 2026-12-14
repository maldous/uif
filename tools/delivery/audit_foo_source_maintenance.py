"""Offline comparison of a first Source maintenance result to a sealed inventory.

No file writes, service control, guard override, rebaseline or issuance of owner
records. The separate owner verifier must authenticate the two ordered service
actions, exact post-image identity, and unchanged claim and replay originals.
An incomplete operation cannot be certified by matching the Git ref alone.
"""
from copy import deepcopy
from dataclasses import asdict, dataclass
from pathlib import Path
import stat

from uif.effect_authority import pinned_sha
from uif.handoff_store import digest, require, wire
from uif.stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinarySource
from uif.stokowski_cloudflare.ordinary_standing_source import (
    INITIAL_SCHEMA, MAINTENANCE_SCHEMA, SourceAuthority, parse_standing_source,
)
from uif.stokowski_foo_successor_baseline import _record, _snapshot
from uif.stokowski_foo_held_installer import _port_identity
from uif.stokowski_foo_held_cutover import HeldOverlayIntent
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from tools.delivery.render_foo_source_maintenance import render_source_maintenance


@dataclass(frozen=True)
class MaintenanceObservation:
    """From an independent owner reader of the original ordered service events."""

    comparison_sha256: str
    verify_source: ControlProcessIdentity
    apply_source: ControlProcessIdentity
    native: ControlProcessIdentity
    verify_event_sha256: str
    apply_event_sha256: str
    verify_result_sha256: str
    apply_result_sha256: str
    before_custody_sha256: str
    after_custody_sha256: str

    def __post_init__(self):
        identities = (self.verify_source, self.apply_source, self.native)
        require(all(type(owner) is ControlProcessIdentity for owner in identities)
                and len({owner.invocation for owner in identities}) == len(identities)
                and pinned_sha(self.verify_event_sha256) != pinned_sha(self.apply_event_sha256),
                'foo_source_audit_identity')
        for field, value in asdict(self).items():
            if field.endswith('_sha256'):
                pinned_sha(value)


def _file(entries, name, pin):
    matches = [row for row in entries if row[:2] == ('file', name)]
    require(len(matches) == 1, 'foo_source_audit_member')
    row = matches[0]
    require(row[-1] == pinned_sha(pin) and row[4] == 0 and stat.S_ISREG(row[6])
            and not row[6] & 0o022 and row[7] == 1, 'foo_source_audit_custody')
    return row


def audit_first_maintenance(*, inputs, verify_approved_input, baseline, baseline_sha256,
        intent, read_snapshot, read_original, read_native_selected, verify_transition):
    """Compare independent observations only. No observation may finish a receipt.

    inputs are the historical renderer arguments, including the observed approval
    time. read_original(path) must read protected canonical records without effects.
    verify_transition must check independent owner evidence for the complete
    comparison, including both service invocations and the inode after replacement.
    """
    ports = (verify_approved_input, read_snapshot, read_original, read_native_selected, verify_transition)
    require(type(intent) is HeldOverlayIntent and all(callable(port) for port in ports)
            and len({_port_identity(port) for port in ports}) == len(ports),
            'foo_source_audit_ports')
    inputs, baseline = deepcopy(inputs), deepcopy(baseline)
    packet = render_source_maintenance(**inputs, verify_approved_input=verify_approved_input)
    owner, paths, approval = inputs['owner'], inputs['paths'], inputs['approval']
    require(digest(baseline) == pinned_sha(baseline_sha256)
            and inputs['selected']['schema'] == INITIAL_SCHEMA
            and owner['installation_sha256'] == intent.installation_sha256
            and owner.get('physical_release_sha256') == pinned_sha(intent.successor_release_sha256)
            and owner['writer_barrier']['operation_sha256'] == intent.operation_sha256
            and baseline['workspace_root'] == owner['workspace_root']
            and baseline['roots']['native-source'] == inputs['profile']['source_root'],
            'foo_source_audit_scope')
    roots = {k: Path(v) for k, v in baseline['roots'].items()}
    workspace = Path(baseline['workspace_root'])
    require(_record(snapshot=baseline['snapshot'], roots=roots, workspace_root=workspace,
                    intent=intent) == baseline, 'foo_source_audit_baseline')
    journal = Path(paths['maintenance_journal'])
    for path in (journal, *(Path(p) for p in packet['paths'].values())):
        require(all(not path.is_relative_to(root) and not root.is_relative_to(path)
                    for root in (*roots.values(), workspace)), 'foo_source_audit_overlap')

    before, markers = _snapshot(baseline['snapshot'])
    entries = dict(before)['native-source']
    leaf = Path(paths['selected']).name
    prior = _file(entries, leaf, inputs['selected_sha256'])
    _file(entries, Path(paths['candidate_record']).name, inputs['candidate_record_sha256'])
    _file(entries, Path(paths['bundle']).name, approval['bundle_sha256'])
    op = approval['operation']
    pointer = dict(schema=MAINTENANCE_SCHEMA, project='UIF', source=approval['source'],
                   operation=op, approval_sha256=inputs['approval_sha256'],
                   bundle_sha256=approval['bundle_sha256'])
    source = parse_standing_source(pointer, 'UIF', SourceAuthority('maldous/uif'))
    expected = {
        Path(paths['selected']): pointer,
        Path(paths['first_original']): inputs['first_original'],
        Path(paths['candidate_record']): inputs['candidate_record'],
        journal/(op+'.intent'): dict(record=pointer, previous_sha256=prior[-1]),
        journal/(op+'.receipt'): dict(schema='uif.foo-source-maintenance-receipt/1',
            operation=op, selected_sha256=digest(pointer), approval_sha256=inputs['approval_sha256']),
    }

    def sample():
        snapshot = deepcopy(read_snapshot())
        after, current_markers = _snapshot(snapshot)
        selected = _file(dict(after)['native-source'], leaf, digest(pointer))
        require(prior[2] == selected[2] and prior[3] != selected[3] and prior[4:8] == selected[4:8]
                and len(wire(pointer)) == selected[8] and current_markers == markers
                and after == tuple((name, tuple(selected if name == 'native-source' and row == prior
                    else row for row in members)) for name, members in before),
                'foo_source_audit_inventory')
        for path, record in expected.items():
            require(wire(read_original(path)) == wire(record), 'foo_source_audit_original')
        for key, path in packet['paths'].items():
            require(wire(read_original(Path(path))) == packet['documents'][key], 'foo_source_audit_enrollment')
        current = read_native_selected('UIF')
        require(type(current) is CurrentOrdinarySource and current == CurrentOrdinarySource(
            source, source.base, Path(paths['bundle']), approval['bundle_sha256']), 'foo_source_audit_native')
        evidence = dict(baseline_sha256=baseline_sha256, operation=op, owner_sha256=inputs['owner_sha256'],
            metadata_sha256=inputs['metadata_sha256'], paths_sha256=inputs['paths_sha256'],
            enrollment=packet['sha256'], original=prior, replacement=selected,
            snapshot_sha256=digest(snapshot), originals={str(p):digest(r) for p,r in expected.items()})
        observed = verify_transition(deepcopy(evidence))
        require(type(observed) is MaintenanceObservation
                and observed.comparison_sha256 == digest(evidence)
                and observed.verify_result_sha256 == digest(dict(status='verified_only', operation=op))
                and observed.apply_result_sha256 == digest(dict(status='applied',
                    receipt=expected[journal/(op+'.receipt')]))
                and observed.before_custody_sha256 == observed.after_custody_sha256 == intent.custody_sha256,
                'foo_source_audit_owner')
        return dict(evidence, observation_sha256=digest(asdict(observed)), comparison_only=True)

    observed = sample()
    require(sample() == observed and digest(read_snapshot()) == observed['snapshot_sha256'], 'foo_source_audit_changed')
    return observed
