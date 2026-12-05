from dataclasses import dataclass, replace
from pathlib import Path
import stat
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from uif.provider_discovery import NormalProviderDiscovery
from uif.provider_pool import ProviderRoute
from uif.stokowski_native_provider_runner import NativeStage
from uif.stokowski_trial_hosted_site import MODELS, bind_release_roles, endpoint
from uif.stokowski_trial_recovery_site import ORIGINAL
from uif.stokowski_trial_unknown_recovery import OPERATION


@dataclass(frozen=True)
class Review:
    route: object = None
    sender: object = None


@dataclass(frozen=True)
class Ports:
    reviewer: Review = Review()


@dataclass(frozen=True)
class Release:
    opencode: object
    ports: Ports = Ports()
    discovery: object = None
    assessment_source_commit: str | None = None
    assessment_run: int | None = None
    assessment_sender: object = None
    reserve_other_role: object = None


class HostedSiteTests(unittest.IsolatedAsyncioTestCase):
    async def test_assessment_reservation_matches_exact_native_stage(self):
        workspace = Path("/disposable")
        assessed = endpoint("assess")
        assessor = SimpleNamespace(route_id="fixture-ernie", client="opencode", model=MODELS["assess"])
        reviewer = ProviderRoute("review", "openrouter", "opencode", MODELS["review"],
                                 "a"*64, "b"*64, "c"*64, "d"*64, "workspace", "project",
                                 "maldous/uif", frozenset({"review"}))
        release = bind_release_roles(Release(SimpleNamespace(workspace=workspace), discovery=NormalProviderDiscovery((), clock=time.time, interval=24, timeout=8)),
                                     assessor, reviewer, source_commit="a" * 40, run=7)
        stage = NativeStage(assessed.issue_id, "UIF-1374", "assess", "assess", 7, 0,
                            assessed.scope_sha256, "plan", workspace)
        with (patch.object(Path, "lstat", return_value=SimpleNamespace(st_mode=stat.S_IFSOCK, st_uid=883)),
              patch("uif.stokowski_trial_hosted_site._previous_assessment_was_unsent", return_value=True)):
            first = await release.reserve_other_role(stage)
            self.assertEqual(first, await release.reserve_other_role(stage))
            self.assertIs(first.invoke, release.assessment_sender)
            self.assertIs(first.selected_route, assessor)
            for altered in (replace(stage, run=6), replace(stage, attempt=-1),
                            replace(stage, scope_sha256="b" * 64), replace(stage, permission_mode="write")):
                self.assertIsNone(await release.reserve_other_role(altered))
        retry = replace(stage, attempt=4)
        predecessor = {
            "issue_id": stage.issue_id, "scope_sha256": stage.scope_sha256, "run": 6,
            "kind": "gate-only", "phase": "complete", "state": "delivery-exception", "target": "assess",
            "unknown_assessment_recovery": {"invocation": OPERATION, "settlement_sha256": ORIGINAL},
        }
        for record, admitted in (
            (predecessor, True),
            ({**predecessor, "provider_intent": {"invocation": "d" * 32}}, False),
            ({**predecessor, "run": 7, "phase": "report-unknown"}, False),
            ({**predecessor, "unknown_assessment_recovery": None}, False),
        ):
            core = SimpleNamespace(publication=SimpleNamespace(read=lambda *_: record))
            with (patch.dict("sys.modules", {"stokowski": core}),
                  patch.object(Path, "lstat", return_value=SimpleNamespace(st_mode=stat.S_IFSOCK, st_uid=883))):
                result = await release.reserve_other_role(retry)
                self.assertEqual(result is not None, admitted)
                if admitted:
                    self.assertEqual(result.stage, retry)
                else:
                    self.assertIsNone(await release.reserve_other_role(stage))

        with patch.object(Path, "lstat", return_value=SimpleNamespace(st_mode=stat.S_IFSOCK, st_uid=1000)):
            self.assertIsNone(await release.reserve_other_role(stage))
