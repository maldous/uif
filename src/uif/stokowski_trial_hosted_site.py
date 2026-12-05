"""Fixed Foo service entry point for the hosted read-only trial roles."""

from dataclasses import replace
import os
from pathlib import Path
import socket
import stat
import re
import subprocess
import sys

from .stokowski_trial_author_transport import TrialAuthorEndpoint
from .stokowski_trial_hosted_transport import bind_hosted_trial_sender, serve_hosted_trial
from .stokowski_trial_openrouter_readback import EXACT_MODEL, EXACT_REVIEW_MODEL
from .stokowski_trial_unknown_recovery import ISSUE_ID, SCOPE_SHA256

MODELS = {"assess": EXACT_MODEL, "review": EXACT_REVIEW_MODEL}
_RUNTIME = Path("/run/uif1374-hosted-readonly")
_CHECKOUT = Path("/var/lib/uif-stokowski/native-core-workspaces/uif/UIF-1374")


def endpoint(role):
    if role not in MODELS:
        raise ValueError("Unknown hosted trial role")
    return TrialAuthorEndpoint(_RUNTIME / role / "worker.sock", 883, 1000, ISSUE_ID, SCOPE_SHA256)


def bind_release_roles(release, assessor, reviewer, *, source_commit, run):
    """Bind both exact site endpoints to the existing Core composition."""
    if (
        assessor.model != MODELS["assess"] or reviewer.model != MODELS["review"]
        or type(run) is not int or run <= 6
        or not isinstance(source_commit, str) or not re.fullmatch(r"[0-9a-f]{40}", source_commit)
    ):
        raise ValueError("Hosted release route or fresh assessment differs")
    review_port = replace(
        release.ports.reviewer, route=reviewer, sender=bind_hosted_trial_sender(endpoint("review"), reviewer, "review"),
    )
    return replace(
        release, assessment_source_commit=source_commit, assessment_run=run,
        assessment_sender=bind_hosted_trial_sender(endpoint("assess"), assessor, "assess"),
        ports=replace(release.ports, reviewer=review_port),
    )


def render_worker_unit(role, staged_module_path):
    """Render one fixed inactive worker unit for a protected release path."""
    endpoint(role)
    if not isinstance(staged_module_path, str) or not re.fullmatch(
        r"/opt/uif-stokowski/[A-Za-z0-9._-]+/(?:runtime\.zip|src)", staged_module_path,
    ):
        raise ValueError("Hosted worker requires the protected staged module path")
    return f"""[Unit]
Description=UIF-1374 hosted {role} worker

[Service]
User=uif-review
Group=user
RuntimeDirectory=uif1374-hosted-readonly/{role}
RuntimeDirectoryMode=0750
UMask=0007
NoNewPrivileges=yes
ProtectHome=yes
ProtectSystem=strict
PrivateTmp=yes
CapabilityBoundingSet=
InaccessiblePaths=-{_CHECKOUT}
LoadCredentialEncrypted=openrouter-api-key:/etc/credstore.encrypted/uif1374-openrouter-api-key.cred
Environment=PYTHONPATH={staged_module_path}
ExecStart=/usr/bin/python3 -m uif.stokowski_trial_hosted_site {role}
""".encode()


def _core_pid():
    result = subprocess.run(
        ("/usr/bin/systemctl", "show", "stokowski-foo.service", "--property=MainPID", "--value"),
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True, timeout=3,
    )
    return int(result.stdout)


def _isolated():
    return os.geteuid() == 883 and not any(
        os.access(path, os.R_OK | os.X_OK) for path in (_CHECKOUT, Path("/home/user"))
    )


def serve(role):
    target = endpoint(role)
    parent = target.path.parent.stat()
    if (
        not _isolated() or parent.st_uid != target.owner_uid
        or not stat.S_ISDIR(parent.st_mode) or stat.S_IMODE(parent.st_mode) & 0o022
    ):
        raise PermissionError("Hosted worker runtime custody is invalid")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        socket_path = target.path
        listener.bind(str(socket_path))
        listener.listen(2)
        socket_path.chmod(0o660)
        while True:
            connection, _ = listener.accept()
            with connection:
                try:
                    serve_hosted_trial(connection, target, role, MODELS[role], _core_pid, _isolated)
                except Exception:
                    # Even provider errors may include remote or prompt data.
                    # The caller treats a lost post-submit response as uncertain.
                    continue


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Expected one fixed hosted trial role")
    serve(sys.argv[1])
