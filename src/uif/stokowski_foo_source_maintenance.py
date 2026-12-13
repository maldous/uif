"""Fixed, separately enrolled Source maintenance before normal publication."""

from dataclasses import asdict
import os
from pathlib import Path
from time import time

from .effect_authority import SourcePin, pinned_sha
from .handoff_store import digest, require, wire
from .quota_handoff import token
from .stokowski_cloudflare.native_composition import _retain_handoff_original
from .stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinarySource
from .stokowski_cloudflare.ordinary_standing_source import (
    INITIAL_SCHEMA, MAINTENANCE_SCHEMA, SourceAuthority, _root, parse_standing_source,
)
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_standing_source_publish import (
    _LIMIT, _owner_lock, _private_original, _replace_standing_source,
)

APPROVAL_SCHEMA = "uif.foo-source-maintenance-approval/1"


def bind_source_maintenance(*, project, authority, installation, release,
        source_root, publication_journal, maintenance_journal, approval_path,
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
    roots = (source_root, publication_journal, maintenance_journal)
    require(isinstance(approval_path, Path),
            "foo_source_maintenance_approval_path")
    require(approval_path.is_absolute() and ".." not in approval_path.parts
            and all(not approval_path.is_relative_to(r) for r in roots)
            and all(not a.is_relative_to(b) for a in roots for b in roots if a != b)
            and len(set(roots)) == 3, "foo_source_maintenance_paths")
    selected = source_root / (project + ".json")

    def approval():
        require(verify_configuration() is not False, "foo_source_maintenance_binding")
        row = protected_record(approval_path)
        require(type(row) is dict and set(row) == {"schema", "project", "installation_sha256",
                "release_sha256", "operation", "predecessor_sha256", "source",
                "bundle_sha256", "valid_until"}
                and row["schema"] == APPROVAL_SCHEMA and digest(row) == approval_sha256
                and (row["project"], row["installation_sha256"], row["release_sha256"])
                    == (project, installation, release)
                and type(row["valid_until"]) is int and row["valid_until"] > 0,
                "foo_source_maintenance_approval")
        pointer = dict(schema=MAINTENANCE_SCHEMA, project=project, source=row["source"],
                       operation=pinned_sha(row["operation"]), approval_sha256=approval_sha256,
                       bundle_sha256=pinned_sha(row["bundle_sha256"]))
        source = parse_standing_source(pointer, project, authority)
        return row, source, pointer, pinned_sha(row["predecessor_sha256"])

    def execute(*, apply):
        with _owner_lock(source_root) as fd:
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

            def verify_current():
                require(approval()[0] == row and clock() < row["valid_until"],
                        "foo_source_maintenance_expired_or_changed")
                require(previous["schema"] in (INITIAL_SCHEMA, MAINTENANCE_SCHEMA)
                        and not any(name.endswith((".publish-intent", ".published"))
                                    for name in os.listdir(publication_journal)),
                        "foo_source_maintenance_publication_active")
                observed = observe_source(source)
                require(type(observed) is CurrentOrdinarySource and observed.source == source
                        and observed.current_develop == source.base
                        and observed.bundle_sha256 == pointer["bundle_sha256"],
                        "foo_source_maintenance_native_source")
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
