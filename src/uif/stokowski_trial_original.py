"""Carry the one authorised author's identity inside Core's owning settlement."""

from functools import wraps
import json
import os
from dataclasses import asdict
from pathlib import Path

from .native_model_adapter import Unavailable
from .handoff_store import digest

_FIELD = "uif1359_trial_original"
ORDINARY_FIELD = "uif1359_ordinary_author_original"


def read_settlement(publication, workspace):
    try:
        directory = publication._open_scoped_directory(workspace, (".stokowski",))
        try:
            raw = publication._read_regular_bytes(
                "settlement.json", max_bytes=1024 * 1024, dir_fd=directory,
            )
        finally:
            os.close(directory)
    except FileNotFoundError:
        return {}
    record = json.loads(raw)
    if type(record) is not dict:
        raise ValueError("Native trial settlement is invalid")
    return record


def retain_trial_original(orchestrator, publication, *, issue_id, workspace, scope, route, ordinary=False):
    """Wrap the existing owner save; preserve its checks and atomic writer."""
    def binding(owner, issue, record):
        return (issue_id, workspace, scope, route) if issue.id == issue_id else None

    _retain_author_original(orchestrator, publication, binding,
                            field=ORDINARY_FIELD if ordinary else _FIELD)


def retain_dynamic_ordinary_original(orchestrator, publication, binding, *, read_retired_original=None):
    """Consume only the scoped selection inherited by the Native worker."""
    # Several independently enrolled author types share the same Core record.
    # Compose their selectors once, rather than nesting writers for one field.
    current = orchestrator.Orchestrator._save_settlement
    selectors = getattr(current, '_uif_ordinary_original_selectors', None)
    if read_retired_original is not None and not callable(read_retired_original):
        raise ValueError('Expected an enrolled ordinary predecessor reader')
    if selectors is not None:
        selectors.append(binding)
        readers = getattr(current, '_uif_ordinary_retirement_readers', None)
        if read_retired_original is not None:
            if readers is None:raise ValueError('Ordinary original wrapper edition differs')
            readers.append(read_retired_original)
        return
    selectors = [binding]
    readers = [] if read_retired_original is None else [read_retired_original]
    def selected(owner, issue, record):
        rows = [row for reader in selectors if (row := reader(owner, issue, record)) is not None]
        exact = [row for row in rows if row[2] is not None and row[3] is not None]
        if exact:
            if any(row != exact[0] for row in exact):
                raise Unavailable('Ordinary author original has conflicting enrolled owners')
            return exact[0]
        return rows[0] if rows else None
    def retired(owner, issue, record):
        rows = [row for reader in readers if (row := reader(owner, issue, record)) is not None]
        if rows and any(row != rows[0] for row in rows):
            raise Unavailable('Ordinary predecessor has conflicting enrolled readback')
        return rows[0] if rows else None
    _retain_author_original(orchestrator, publication, selected, field=ORDINARY_FIELD, dynamic=True, read_retired_original=retired)
    orchestrator.Orchestrator._save_settlement._uif_ordinary_original_selectors = selectors
    orchestrator.Orchestrator._save_settlement._uif_ordinary_retirement_readers = readers


def _retain_author_original(orchestrator, publication, binding, *, field, dynamic=False, read_retired_original=None):
    native_save = orchestrator.Orchestrator._save_settlement

    @wraps(native_save)
    def save(owner, issue, record):
        selected = binding(owner, issue, record)
        if selected is None:
            return native_save(owner, issue, record)
        issue_id, workspace, scope, route = selected
        if owner._settlement_path(issue) != workspace or issue.id != issue_id:
            raise Unavailable("Native trial settlement workspace changed")

        prior = read_settlement(publication, workspace)
        original = prior.get(field)
        if original is not None:
            if type(original) is not dict or record.get(field, original) != original:
                raise Unavailable("Native trial original changed")
        elif field in record:
            raise Unavailable("Native trial original lacks its owning preimage")

        history_key = 'uif1359_ordinary_author_handoffs'
        history = prior.get(history_key, [])
        if history:
            if field != ORDINARY_FIELD or type(history) is not list or record.get(history_key, history) != history:
                raise Unavailable('Ordinary predecessor history changed')
            record[history_key] = history
        intent = record.get("provider_intent")
        if (
            record.get("state") == "investigate"
            and record.get("issue_id") == issue_id
            and record.get("scope_sha256") == scope
            and type(intent) is dict
            and (not dynamic or route is not None and intent.get("selected_route") ==
                 {**asdict(route), "roles": sorted(route.roles)})
            and (intent.get("route_id"), intent.get("client"), intent.get("model"), intent.get("role"))
            == (route.route_id, route.client, route.model, "author")
        ):
            identity = {
                "issue_id": issue_id, "identifier": record["identifier"],
                "workspace": str(workspace), "scope": scope, "run": record["run"],
                "attempt": record.get("attempt") or 0, "intent": intent,
            }
            if original is None:
                original = {**identity, "disposition": "unresolved"}
            elif any(original.get(key) != value for key, value in identity.items()):
                if any(original.get(key) != identity[key] for key in
                       ("issue_id", "identifier", "workspace", "scope")):
                    raise Unavailable("Native trial author original differs")
                if permits_author_retry(original, identity["run"], identity["attempt"], intent.get("invocation")):
                    prior_attempts = original.get("not_invoked", [])
                    previous = {key: value for key, value in original.items() if key != "not_invoked"}
                    original = {**identity, "disposition": "unresolved",
                                "not_invoked": [*prior_attempts, previous]}
                else:
                    # New authority after an independently declined real send is
                    # a handoff, never a claim that the old send did not happen.
                    retired = (read_retired_original(owner, issue, record)
                               if dynamic and field == ORDINARY_FIELD and read_retired_original is not None else None)
                    marker = retired.get('native_author_decline_retirement') if type(retired) is dict else None
                    if (type(marker) is not dict or retired.get(field) != original
                            or retired.get('phase') != 'complete'
                            or marker.get('disposition') != 'operator-declined-after-send'
                            or marker.get('provider_outcome') != 'unknown'
                            or original.get('disposition') != 'unresolved'
                            or retired.get('provider_intent') != original.get('intent')
                            or retired.get('provider_receipt') is not None
                            or retired.get('scope_sha256') != scope
                            or retired.get('issue_id') != issue_id
                            or retired.get('identifier') != issue.identifier):
                        raise Unavailable("Native trial author original differs")
                    handoff = {'schema':'uif.native-ordinary-authority-handoff/1',
                        'predecessor_original':original,'retired_frame_sha256':digest(retired),
                        'retirement':marker,'successor_identity':identity}
                    record[history_key] = [*history, handoff]
                    original = {**identity, 'disposition':'unresolved'}
            receipt = record.get("provider_receipt")
            if (record.get("phase") == "complete" and record.get("provider_outcome") == "not-invoked"
                    and receipt is None and original["disposition"] == "unresolved"):
                original = {**original, "disposition": "not-invoked"}
            if (
                record.get("phase") == "complete"
                and record.get("target") == "independent-review"
                and record.get("report_posted") is True
                and type(receipt) is dict
                and all(receipt.get(key) == value for key, value in intent.items())
                and type(receipt.get("author_workspace_receipt")) is str
                and receipt.get("session_id")
                and receipt["session_id"] == record.get("session_id")
            ):
                completed = {**original, "disposition": "complete", "receipt": receipt}
                if original["disposition"] == "not-invoked" or (
                    original["disposition"] == "complete" and original != completed
                ):
                    raise Unavailable("Completed native trial receipt changed")
                original = completed
        if original is not None:
            record[field] = original
        return native_save(owner, issue, record)

    orchestrator.Orchestrator._save_settlement = save


def original_for_stage(publication, stage, route, *, ordinary=False):
    settlement = read_settlement(publication, stage.workspace)
    original = settlement.get(ORDINARY_FIELD if ordinary else _FIELD)
    if original is None:
        prior = settlement.get("provider_intent")
        if (settlement.get("state") == "investigate" and type(prior) is dict
                and prior.get("route_id") == route.route_id):
            raise Unavailable("Retained author intent lacks trial reconciliation")
        return None
    if (
        type(original) is not dict
        or (original.get("issue_id"), original.get("identifier"), original.get("workspace"),
            original.get("scope"))
        != (stage.issue_id, stage.issue_identifier, str(stage.workspace), stage.scope_sha256)
        or type(original.get("run")) is not int
        or type(original.get("attempt")) is not int
        or original.get("disposition") not in {"unresolved", "complete", "not-invoked"}
    ):
        raise Unavailable("Retained native trial original does not match this workspace and scope")
    intent = original.get("intent")
    if type(intent) is not dict or (intent.get("route_id"), intent.get("client"), intent.get("model")) != (
        route.route_id, route.client, route.model,
    ):
        raise Unavailable("Retained native trial route differs")
    if original["disposition"] == "complete":
        from .stokowski_native_author_receipt import restore_native_author_receipt

        receipt = original.get("receipt")
        if (type(receipt) is not dict
                or any(receipt.get(key) != value for key, value in intent.items())
                or type(receipt.get("author_workspace_receipt")) is not str):
            raise Unavailable("Retained native trial completion is invalid")
        writer = restore_native_author_receipt(
            receipt["author_workspace_receipt"].encode("ascii"), route=route,
            operation=intent.get("invocation"), session_id=receipt.get("session_id"),
        )
        if (writer.issue_id, writer.identifier, writer.scope_sha256, writer.run, writer.attempt) != (
            stage.issue_id, stage.issue_identifier, stage.scope_sha256,
            original["run"], original["attempt"],
        ):
            raise Unavailable("Retained native author receipt differs from the original")
    return original


def permits_author_retry(original, run, attempt, invocation):
    """Only a positively unstarted send can admit a later Core attempt."""
    return (
        original["disposition"] == "not-invoked"
        and run == original["run"]
        and type(attempt) is int and attempt > original["attempt"]
        and isinstance(invocation, str) and bool(invocation)
        and invocation != original["intent"].get("invocation")
    )
