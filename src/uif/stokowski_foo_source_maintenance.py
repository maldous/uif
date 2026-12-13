"""Fixed, separately enrolled Source maintenance before normal publication."""

from dataclasses import asdict
import os
import re
import stat
from pathlib import Path
from time import time

from .effect_authority import SourcePin, pinned_sha
from .handoff_store import digest, require, wire
from .quota_handoff import token
from .stokowski_cloudflare.native_composition import _retain_handoff_original
from .stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinarySource
from .stokowski_cloudflare.ordinary_standing_source import (
    INITIAL_SCHEMA, MAINTENANCE_SCHEMA, PUBLICATION_SCHEMA, SourceAuthority, _root, parse_standing_source,
)
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_plan_ready import Selection
from .stokowski_foo_release_events import release_transition_lock
from .stokowski_foo_standing_source_publish import (
    _LIMIT, _owner_lock, _private_original, _replace_standing_source,
)

APPROVAL_SCHEMA = "uif.foo-source-maintenance-approval/1"


def _event_names(root, native_uid):
    """Observe the existing Native-owned outbox without changing its custody."""
    require(isinstance(root, Path) and root.is_absolute() and root != Path("/")
            and ".." not in root.parts and type(native_uid) is int and native_uid > 0,
            "foo_source_maintenance_events_binding")
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        info = os.fstat(fd)
        require(info.st_uid == native_uid and stat.S_IMODE(info.st_mode) == 0o700
                and root.resolve(strict=True) == root and root.lstat() == info,
                "foo_source_maintenance_events_custody")
        return os.listdir(fd)
    finally:
        os.close(fd)


def bind_source_maintenance(*, project, authority, installation, release,
        source_root, publication_journal, refresh_journal, release_events, native_uid, checkout_approvals,
        maintenance_journal, approval_path,
        approval_sha256, verify_configuration, observe_source, clock=time):
    """Return fixed verify/apply ports; the caller cannot supply operation inputs.

    The enrolled owner pins the approval separately and supplies independent
    Native source readback. This does not stage bundles or enroll a caller.
    """
    token(project)
    installation, release, approval_sha256 = map(pinned_sha, (installation, release, approval_sha256))
    require(type(authority) is SourceAuthority
            and all(callable(p) for p in (verify_configuration, observe_source, clock)),
            "foo_source_maintenance_binding")
    source_root, publication_journal, maintenance_journal = map(
        _root, (source_root, publication_journal, maintenance_journal))
    refresh_journal, checkout_approvals = map(_root, (refresh_journal, checkout_approvals))
    _event_names(release_events, native_uid)
    roots = (source_root, publication_journal, maintenance_journal, refresh_journal,
             release_events, checkout_approvals)
    require(isinstance(approval_path, Path),
            "foo_source_maintenance_approval_path")
    require(approval_path.is_absolute() and ".." not in approval_path.parts
            and all(not approval_path.is_relative_to(r) for r in roots)
            and all(not a.is_relative_to(b) for a in roots for b in roots if a != b)
            and len(set(roots)) == len(roots), "foo_source_maintenance_paths")
    selected = source_root / (project + ".json")

    def approval():
        require(verify_configuration() is not False, "foo_source_maintenance_binding")
        row = protected_record(approval_path)
        require(type(row) is dict and set(row) == {"schema", "project", "installation_sha256",
                "release_sha256", "operation", "predecessor_sha256", "source",
                "bundle_sha256", "valid_until", "first_original_sha256"}
                and row["schema"] == APPROVAL_SCHEMA and digest(row) == approval_sha256
                and (row["project"], row["installation_sha256"], row["release_sha256"])
                    == (project, installation, release)
                and type(row["valid_until"]) is int and row["valid_until"] > 0,
                "foo_source_maintenance_approval")
        pointer = dict(schema=MAINTENANCE_SCHEMA, project=project, source=row["source"],
                       operation=pinned_sha(row["operation"]), approval_sha256=approval_sha256,
                       bundle_sha256=pinned_sha(row["bundle_sha256"]))
        source = parse_standing_source(pointer, project, authority)
        pinned_sha(row["first_original_sha256"])
        return row, source, pointer, pinned_sha(row["predecessor_sha256"])

    def check_lineage(previous, first_pin):
        first = protected_record(publication_journal / "first-standing-source.original")
        require(type(first) is dict and set(first) == {"schema", "installation_sha256",
                "release_sha256", "selection", "predecessor_sha256", "source"}
                and first["schema"] == "uif.foo-approved-first-standing-source/1"
                and digest(first) == first_pin and type(first["selection"]) is dict,
                "foo_source_maintenance_first_original")
        pinned_sha(first["release_sha256"])
        pinned_sha(first["predecessor_sha256"])
        selected_original = Selection(**first["selection"])
        initial = dict(schema=INITIAL_SCHEMA, project=project, source=first["source"])
        original_source = parse_standing_source(initial, project, authority)
        require((selected_original.installation, selected_original.project, selected_original.source) ==
                (pinned_sha(first["installation_sha256"]), project, digest(asdict(original_source))),
                "foo_source_maintenance_first_original")
        if previous["schema"] == INITIAL_SCHEMA:
            require(previous == initial, "foo_source_maintenance_first_original")
        elif previous["schema"] == MAINTENANCE_SCHEMA:
            op = previous["operation"]
            held = _private_original(maintenance_journal, op + ".intent")
            require(type(held) is dict and set(held) == {"record", "previous_sha256"}
                    and held["record"] == previous, "foo_source_maintenance_lineage")
            pinned_sha(held["previous_sha256"])
        else:
            require(False, "foo_source_maintenance_publication_active")

    def successor_observed(pointer, operation):
        predecessor_pin = digest(pointer)
        for folder, suffix, schema in ((publication_journal, ".publish-intent", PUBLICATION_SCHEMA),
                                       (maintenance_journal, ".intent", MAINTENANCE_SCHEMA)):
            for name in os.listdir(folder):
                if not re.fullmatch(r"[a-f0-9]{64}" + re.escape(suffix), name):
                    continue
                successor = _private_original(folder, name)
                if not isinstance(successor, dict) or successor.get("previous_sha256") != predecessor_pin:
                    continue
                target = successor.get("record")
                if (type(target) is dict and target.get("schema") == schema
                        and target.get("operation") == name[:-len(suffix)]
                        and target["operation"] != operation):
                    parse_standing_source(target, project, authority)
                    return True
        return False

    def no_release_transition():
        # A crash between authority release and its durable notice is still
        # pending; the release writer records intent before either effect.
        require(not any(name.endswith((".publish-intent", ".published"))
                        for name in os.listdir(publication_journal))
                and not any(name.endswith(".source-intent") for name in os.listdir(refresh_journal))
                and not any(re.fullmatch(r"[a-f0-9]{64}\.(notice|delivered|release-intent)", name)
                            for name in _event_names(release_events, native_uid))
                and not any(re.fullmatch(r"approved-[a-f0-9]{64}\.json", name)
                            for name in os.listdir(checkout_approvals)),
                "foo_source_maintenance_publication_active")

    def execute(*, apply):
        with release_transition_lock(release_events, native_uid, exclusive=True) as event_current, \
                _owner_lock(source_root) as fd:
            event_current()
            row, source, pointer, predecessor = approval()
            op = pointer["operation"]
            intent_name, receipt_name = op + ".intent", op + ".receipt"
            intent = {"record": pointer, "previous_sha256": predecessor}
            receipt = {"schema": "uif.foo-source-maintenance-receipt/1",
                       "operation": op, "selected_sha256": digest(pointer),
                       "approval_sha256": approval_sha256}
            saved = _private_original(maintenance_journal, intent_name)
            done = _private_original(maintenance_journal, receipt_name)
            require(saved is None or saved == intent, "foo_source_maintenance_original")
            if done is not None:
                require(saved == intent and done == receipt, "foo_source_maintenance_original")
                return {"status": "already_applied", "receipt": receipt}
            previous = protected_record(selected)
            parse_standing_source(previous, project, authority)

            def finish():
                if apply:
                    os.fsync(fd)
                    _retain_handoff_original(maintenance_journal, receipt_name, wire(receipt), _LIMIT)
                return {"status": "applied" if apply else "effect_observed", "receipt": receipt}

            if previous == pointer:
                require(saved == intent, "foo_source_maintenance_original")
                return finish()
            if saved == intent and successor_observed(pointer, op):
                return finish()

            def verify_current():
                require(approval()[0] == row and clock() < row["valid_until"],
                        "foo_source_maintenance_expired_or_changed")
                check_lineage(previous, row["first_original_sha256"])
                no_release_transition()
                observed = observe_source(source)
                require(type(observed) is CurrentOrdinarySource and observed.source == source
                        and observed.current_develop == source.base
                        and observed.bundle_sha256 == pointer["bundle_sha256"],
                        "foo_source_maintenance_native_source")
                require(approval()[0] == row and clock() < row["valid_until"],
                        "foo_source_maintenance_expired_or_changed")
                event_current()
                no_release_transition()
                require(protected_record(selected) == previous, "foo_source_maintenance_predecessor")
                return True

            require(digest(previous) == predecessor, "foo_source_maintenance_predecessor")
            require(SourcePin(**previous["source"]) != source, "foo_source_maintenance_same_source")
            if not apply:
                verify_current()
                return {"status": "verified_only", "operation": op}
            _replace_standing_source(fd, selected, previous, maintenance_journal, intent_name,
                                     intent, verify_current, recheck=verify_current)
            return finish()

    return lambda: execute(apply=False), lambda: execute(apply=True)
