"""Fixed Foo service entry point for the hosted read-only trial roles."""

from dataclasses import replace
from hashlib import sha256
import logging
import os
from pathlib import Path
import socket
import stat
import re
import subprocess
import sys
import time

from .handoff_store import digest
from .provider_discovery import Adapter, NormalProviderDiscovery
from .provider_pool import RouteAvailability
from .stokowski_native_provider_runner import ReservedSender
from .stokowski_trial_author_transport import TrialAuthorEndpoint, _encode
from .stokowski_trial_hosted_capture import CompletionCapture
from .stokowski_trial_hosted_transport import bind_hosted_account_reader, bind_hosted_trial_sender, serve_hosted_trial
from .stokowski_trial_openrouter_readback import EXACT_MODEL, EXACT_REVIEW_MODEL, REVIEW_MODEL, eligible, observe
from .stokowski_trial_recovery_site import ORIGINAL, RUN7_ORIGINAL, RUN8_ORIGINAL
from .stokowski_trial_unknown_recovery import ISSUE_ID, RUN6, RUN7, RUN8, RUN9, RUN9_ORIGINAL, RUN10, RUN10_ORIGINAL, RUN11, RUN11_ORIGINAL, SCOPE_SHA256

MODELS = {"assess": EXACT_MODEL, "review": EXACT_REVIEW_MODEL}
_RUNTIME = Path("/run/uif1374-hosted-readonly")
_CHECKOUT = Path("/var/lib/uif-stokowski/native-core-workspaces/uif/UIF-1374")


def endpoint(role):
    if role not in MODELS:
        raise ValueError("Unknown hosted trial role")
    return TrialAuthorEndpoint(_RUNTIME / role / "worker.sock", 883, 1000, ISSUE_ID, SCOPE_SHA256)


def _previous_assessment_was_unsent(stage):
    """A retry can proceed only while the sealed predecessor remains current."""
    from stokowski import publication

    if stage.run == 7:
        prior, expected = RUN6, ORIGINAL
    elif stage.run == 8:
        prior, expected = RUN7, RUN7_ORIGINAL
    elif stage.run == 9:
        prior, expected = RUN8, RUN8_ORIGINAL
    elif stage.run == 10:
        prior, expected = RUN9, RUN9_ORIGINAL
    elif stage.run == 11:
        prior, expected = RUN10, RUN10_ORIGINAL
    elif stage.run == 12:
        prior, expected = RUN11, RUN11_ORIGINAL
    else:
        return False
    record = publication.read(stage.workspace, Path(".stokowski/settlement.json"))
    retained = record.get("unknown_assessment_recovery")
    return (
        (record.get("issue_id"), record.get("scope_sha256"), record.get("run"),
         record.get("kind"), record.get("phase"), record.get("state"), record.get("target"))
        == (ISSUE_ID, SCOPE_SHA256, prior.run, "gate-only", "complete", "delivery-exception", "assess")
        and not record.get("provider_intent")
        and type(retained) is dict
        and (retained.get("invocation"), retained.get("settlement_sha256")) == (prior.operation, expected)
    )


def bind_release_roles(release, assessor, reviewer, *, source_commit, run):
    """Bind both exact site endpoints to the existing Core composition."""
    if (
        assessor.model != MODELS["assess"] or reviewer.model != MODELS["review"]
        or type(run) is not int or run <= 6
        or not isinstance(source_commit, str) or not re.fullmatch(r"[0-9a-f]{40}", source_commit)
    ):
        raise ValueError("Hosted release route or fresh assessment differs")
    assess_endpoint = endpoint("assess")
    assess_sender = bind_hosted_trial_sender(assess_endpoint, assessor, "assess")

    async def reserve_assessment(stage):
        if (
            (stage.issue_id, stage.scope_sha256, stage.workspace) !=
            (assess_endpoint.issue_id, assess_endpoint.scope_sha256, release.opencode.workspace)
            or (stage.stage, stage.role, stage.permission_mode, stage.run)
            != ("assess", "assess", "plan", run)
            or type(stage.attempt) is not int or stage.attempt < 0
        ):
            return None
        try:
            socket_info = assess_endpoint.path.lstat()
            if not stat.S_ISSOCK(socket_info.st_mode) or socket_info.st_uid != assess_endpoint.owner_uid:
                return None
            if not _previous_assessment_was_unsent(stage):
                return None
        except (OSError, ValueError, RuntimeError):
            return None
        # Core asserts the current task and Linear issue, then persists this
        # provider intent before calling the sender. This ID grants no custody.
        operation = sha256(_encode({
            "issue": stage.issue_id, "scope": stage.scope_sha256, "run": stage.run,
            "attempt": stage.attempt, "role": stage.role, "source": source_commit,
            "route": assessor.route_id, "model": assessor.model,
        })).hexdigest()[:32]
        return ReservedSender(
            stage, assessor.route_id, assessor.client, assessor.model, operation, assess_sender, assessor,
        )

    review_port = replace(
        release.ports.reviewer, route=reviewer, sender=bind_hosted_trial_sender(endpoint("review"), reviewer, "review"),
    )
    review_reader = bind_hosted_account_reader(endpoint("review"))

    def project_review(row, request):
        if not eligible(row, time.time(), model=REVIEW_MODEL):
            return None
        observed = row["observed_at"]
        return RouteAvailability(
            reviewer, request, "available", observed, observed + 90, digest(row), True, True, True,
        )

    existing = release.discovery
    discovery = NormalProviderDiscovery(
        (*existing.adapters, Adapter(reviewer, review_reader, project_review)),
        clock=existing.clock, interval=existing.interval, timeout=existing.timeout,
        diagnostics=existing.diagnostics,
    )
    return replace(
        release, discovery=discovery, assessment_source_commit=source_commit, assessment_run=run,
        assessment_sender=assess_sender, reserve_other_role=reserve_assessment,
        ports=replace(release.ports, reviewer=review_port),
    )


def ordinary_endpoint(role):
    from .stokowski_trial_hosted_transport import OrdinaryHostedEndpoint

    return OrdinaryHostedEndpoint(Path("/run/uif-ordinary-hosted") / role / "worker.sock", role)


def render_worker_unit(role, staged_module_path, *, ordinary=False):
    """Render one fixed inactive worker unit for a protected release path."""
    (ordinary_endpoint if ordinary else endpoint)(role)
    if ordinary and role == "review":
        raise ValueError("Ordinary reviewer requires its enrolled render_review_unit configuration")
    if not isinstance(staged_module_path, str) or not re.fullmatch(
        r"/opt/uif-stokowski/[A-Za-z0-9._-]+/(?:runtime\.zip|src)", staged_module_path,
    ):
        raise ValueError("Hosted worker requires the protected staged module path")
    runtime = "uif-ordinary-hosted" if ordinary else "uif1374-hosted-readonly"
    state = "uif-ordinary-hosted-completions" if ordinary else "uif1374-hosted-completions"
    hidden = "/var/lib/uif-stokowski/native-core-workspaces" if ordinary else _CHECKOUT
    argument = " ordinary" if ordinary else ""
    description = "UIF ordinary" if ordinary else "UIF-1374"
    return f"""[Unit]
Description={description} hosted {role} worker

[Service]
User=uif-review
Group=user
RuntimeDirectory={runtime}/{role}
RuntimeDirectoryMode=0750
StateDirectory={state}/{role}
StateDirectoryMode=0700
UMask=0007
NoNewPrivileges=yes
ProtectHome=yes
ProtectSystem=strict
PrivateTmp=yes
CapabilityBoundingSet=
InaccessiblePaths=-{hidden}
LoadCredentialEncrypted=openrouter-api-key:/etc/credstore.encrypted/uif1374-openrouter-api-key.cred
Environment=PYTHONPATH={staged_module_path}
ExecStart=/usr/bin/python3 -m uif.stokowski_trial_hosted_site {role}{argument}
""".encode()


def _core_pid():
    result = subprocess.run(
        ("/usr/bin/systemctl", "show", "stokowski-foo.service", "--property=MainPID", "--value"),
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True, timeout=3,
    )
    return int(result.stdout)


def _isolated(*, ordinary=False):
    hidden = Path("/var/lib/uif-stokowski/native-core-workspaces") if ordinary else _CHECKOUT
    return os.geteuid() == 883 and not any(
        os.access(path, os.R_OK | os.X_OK) for path in (hidden, Path("/home/user"))
    )


def serve(role, *, ordinary=False, ordinary_enrollment=None):
    """Serve an enrolled endpoint; ordinary review needs its typed role binding."""
    if ordinary and role == "review":
        from .stokowski_trial_hosted_transport import _review_enrollments

        try:
            _review_enrollments(ordinary_enrollment)
        except ValueError as exc:
            raise PermissionError("Ordinary reviewer needs an authenticated role enrollment") from exc
    elif ordinary_enrollment is not None:
        raise ValueError("Only the ordinary reviewer accepts a role enrollment")
    target = (ordinary_endpoint if ordinary else endpoint)(role)
    def isolated():
        return _isolated(ordinary=ordinary)
    parent = target.path.parent.stat()
    if (
        not isolated() or parent.st_uid != target.owner_uid
        or not stat.S_ISDIR(parent.st_mode) or stat.S_IMODE(parent.st_mode) & 0o022
    ):
        raise PermissionError("Hosted worker runtime custody is invalid")
    state = "uif-ordinary-hosted-completions" if ordinary else "uif1374-hosted-completions"
    capture = CompletionCapture(Path("/var/lib") / state / role)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        socket_path = target.path
        listener.bind(str(socket_path))
        listener.listen(2)
        socket_path.chmod(0o660)
        while True:
            connection, _ = listener.accept()
            with connection:
                try:
                    serve_hosted_trial(
                        connection, target, role, None if ordinary else MODELS[role], _core_pid, isolated,
                        read_account=(lambda: observe(model=REVIEW_MODEL, provider="Nvidia")) if role == "review" else None,
                        capture=capture, ordinary_enrollment=ordinary_enrollment,
                    )
                except Exception:
                    # Even provider errors may include remote or prompt data.
                    # The caller treats a lost post-submit response as uncertain.
                    continue


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3) or (len(sys.argv) == 3 and sys.argv[2] != "ordinary"):
        raise SystemExit("Expected one fixed hosted trial role")
    logging.basicConfig(level=logging.WARNING)
    for module in ("stokowski_trial_hosted_transport", "stokowski_trial_hosted_worker"):
        logging.getLogger(f"uif.{module}").setLevel(logging.INFO)
    serve(sys.argv[1], ordinary=len(sys.argv) == 3)
