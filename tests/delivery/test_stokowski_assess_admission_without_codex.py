from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from uif.stokowski_cloudflare.native_composition import NativeComposition
from uif.stokowski_cloudflare.native_provisioned_assignments import AssignmentView


@pytest.mark.parametrize("state,expected", [("assess", True), ("investigate", False)])
def test_only_protected_ui_assess_accepts_a_provider_neutral_owner(state, expected):
    composition = NativeComposition(SimpleNamespace(routes={}), "/unused")
    admission = {"project": "UIF", "scope_sha256": "scope", "attempt": "claim",
                 "read_paths": [], "write_roots": []}
    provisioned = {"project": "UIF", "assignment": {"project": "UIF", "scope_sha256": "scope"},
                   "admissions": {state: admission}, "grant_sha256": "pinned-grant"}
    record = {"assignments": AssignmentView({}, lambda issue: provisioned, lambda: ("issue",)),
              "coordinator_epoch": 7, "workspace_id": "workspace"}
    composition.installation = lambda: record
    composition._provisioned_record = Mock(return_value=provisioned)
    from dataclasses import make_dataclass
    Grant = make_dataclass("Grant", [("expected_grant_sha256", str)])
    composition._assignment_grant = Mock(return_value=Grant("unused"))

    assert composition.assess_only_admission("UIF", "issue", "scope") == (admission if expected else None)
    grant = composition.assignment("UIF", "issue", "scope")
    assert getattr(grant, "expected_grant_sha256", None) == ("pinned-grant" if expected else None)
    assert composition.assess_only_admission("UIF", "issue", "different") is None
    assert composition.assignment("UIF", "issue", "different") is None
    assert composition.assess_only_admission("OffMenu", "issue", "scope") is None

    # A static assignment never borrows a dynamic no-write exception.
    record["assignments"]["issue"] = provisioned["assignment"]
    assert composition.assess_only_admission("UIF", "issue", "scope") is None
    assert composition.assignment("UIF", "issue", "scope") is None
