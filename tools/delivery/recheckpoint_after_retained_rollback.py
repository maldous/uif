"""Build a distinct checkpoint after verified rollback, never reinstate dashboard rows."""
from hashlib import sha256
from io import BytesIO
import json
from zipfile import ZipFile

from .verify_retained_cutover_checkpoint import CheckpointMismatch, retained_rows, verify_checkpoint


def recheckpoint_after_rollback(prior, *, expected_pin, intent, terminal, before_live, manager,
                               live_now, read_original, captured_at, control_disposition=None):
    """Carry immutable historical settlement bytes, not inferred live manager state."""
    if (type(intent) is not dict or type(terminal) is not dict
            or terminal.get("disposition") not in ("rolled_back", "local_parked_control_retained")
            or terminal.get("selection_sha256") != intent.get("selection_sha256")
            or intent.get("checkpoint_sha256") != expected_pin):
        raise CheckpointMismatch("prior exact rollback not verified")
    if terminal["disposition"] == "local_parked_control_retained":
        expected = "retained-" + terminal["selection_sha256"]
        if (type(control_disposition) is not dict
                or control_disposition.get("outcome") != "replacement_bound"
                or control_disposition.get("active_request_id") != expected
                or type(control_disposition.get("ack")) is not dict
                or control_disposition["ack"].get("request_id") != expected
                or control_disposition["ack"].get("status") != "original_acknowledged"):
            raise CheckpointMismatch("parked predecessor's Control original not reconciled")
    stamp = intent["stopped_timeline"]
    before_manager = {"ActiveState": "active", "InvocationID": stamp["InvocationID"],
                      "MainPID": str(stamp["MainPID"])}
    verify_checkpoint(prior, expected_sha256=expected_pin, manager=before_manager,
                      live_state=before_live, read_live_original=read_original)
    now = retained_rows(live_now)
    if (manager["ActiveState"] != "active" or manager["InvocationID"] == stamp["InvocationID"]
            or now["running"] or now["retrying"] != retained_rows(before_live)["retrying"]):
        raise CheckpointMismatch("rollback did not retain the exact paused retries")
    run = BytesIO()
    with ZipFile(BytesIO(prior)) as pre, ZipFile(run, mode="w") as out:
        original = json.loads(pre.read("manifest.json"))
        manifest = {**original, "version": 2, "prior_checkpoint_sha256": expected_pin,
                    "captured_at": captured_at, "manager": manager, "rows": now,
                    "historical_running": sorted(original["rows"]["running"]
                        + original.get("historical_running", []), key=lambda row: row["issue_identifier"])}
        out.writestr("manifest.json", json.dumps(manifest, sort_keys=True, separators=(",", ":")))
        for leaf in sorted(original["files"]):
            name = "retained/" + leaf
            out.writestr(name, pre.read(name))
    raw = run.getvalue()
    pin = sha256(raw).hexdigest()
    verify_checkpoint(raw, expected_sha256=pin, manager=manager, live_state=live_now,
                      read_live_original=read_original)
    return raw, pin
