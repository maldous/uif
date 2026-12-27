"""Inactive projection of a local OffMenu validation into review evidence.

This module is deliberately not imported by the incumbent reader or publisher.
It only reads an already-complete local receipt, then constructs the bounded
input that a separately adopted reader could bind to a native review stage.
"""
from offmenu_local_validation import ACTOR, ROUTE, observe
from offmenu_review_receipt import _review_receipt_with_input
from offmenu_validation import COMMANDS, fingerprint, hexsha, request_for, require


SCHEMA = "offmenu-local-post-validation/v1"


def local_review_input(stage, *, root, policy_sha256, capacity_policy_sha256,
                       implementation_actors):
    """Read one exact local receipt and return only bounded review evidence."""
    validation = observe(stage, root=root, policy_sha256=policy_sha256,
                         capacity_policy_sha256=capacity_policy_sha256,
                         implementation_actors=implementation_actors)
    request = request_for(stage)
    require(validation["identity"] == request["identity"], "local validation identity")
    checks = validation["checks"]
    require(isinstance(checks, list) and bool(checks)
            and [step["argv"] for step in checks] == COMMANDS
            and all(step["required"] is True and step["status"] == "succeeded"
                    and type(step["exit_code"]) is int and step["exit_code"] == 0
                    and step["skipped"] is False and hexsha(step["log_sha256"], 64)
                    for step in checks), "local successful checks")
    return {
        "version": SCHEMA,
        "route": ROUTE,
        "executor_actor": ACTOR,
        "validation_schema": validation["version"],
        "operation_key": validation["operation_key"],
        "outputs": validation["outputs"],
        "environment_sha256": validation["environment_sha256"],
        "dependencies_sha256": validation["dependencies_sha256"],
        "policy_sha256": validation["policy_sha256"],
        "capacity_policy_sha256": validation["capacity_policy_sha256"],
        "original": request["identity"],
        "validation_receipt_sha256": fingerprint(validation),
        "checks": [{key: step[key] for key in
                    ("id", "argv", "required", "status", "exit_code", "log_sha256")}
                   for step in checks],
        "source_clean": True,
        "child_tree_gone": True,
        "coverage": "Source npm ci and web tests only; no product or release acceptance.",
    }


def local_review_receipt(stage, history, pinned, verdict_raw, *, root,
                         policy_sha256, capacity_policy_sha256,
                         implementation_actors):
    """Bind a distinct native reviewer to the local receipt without adoption."""
    from offmenu_enrollment import actor_for
    authors = [a for a in history if a.get("Identifier") == stage["identifier"]
               and a.get("runID") == stage["run_id"] and not a.get("Kind")]
    require(len(authors) == 1 and not authors[0].get("nativeCommittedStageRecovery")
            and not authors[0].get("nativeVerifiedUnsent")
            and not authors[0].get("nativeResumed")
            and actor_for(stage, pinned, authors[0]) == list(implementation_actors),
            "original local implementation actor")
    require(not any(k.startswith("review:" + pinned["route"]["reviewer_profile"] + ":terminal:")
                    for k in pinned["native_stages"]), "fresh local reviewer only")
    visible = local_review_input(
        stage, root=root, policy_sha256=policy_sha256,
        capacity_policy_sha256=capacity_policy_sha256,
        implementation_actors=implementation_actors,
    )
    return _review_receipt_with_input(
        stage, visible, history, pinned, verdict_raw,
        implementation_actors=implementation_actors,
    )
