"""Canonical admission evidence available to both generations of the journal reader."""
from dataclasses import asdict

from .handoff_store import digest


def author_admission_record(admission, fence, baseline):
    """Canonical pre-dispatch original shared by Native and Control readback."""
    return {"schema": "uif.author-only-admission/1", "admission_sha256": digest({
        "project": admission.project, "identifier": admission.issue_identifier,
        "assignment": asdict(admission.assignment), "workspace": str(admission.workspace),
        "directory": list(admission.workspace_directory), "paths": list(admission.approved_paths),
        "placement_sha256": admission.placement_sha256,
    }), "fence": asdict(fence), "baseline_sha256": baseline}
