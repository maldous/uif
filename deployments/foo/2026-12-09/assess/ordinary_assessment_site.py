from pathlib import Path
import asyncio
import subprocess
import json
from dataclasses import replace
from uif.stokowski_ordinary_assessment_generation import OrdinaryAssessmentAuthority
import re
from uif.openrouter_catalogue import OpenRouterCatalogueReader
from uif.provider_catalogue_refresh import ProviderCatalogueRefresh
from uif.stokowski_mixed_routing import MixedRoutingRelease, bind_mixed_routing
from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner

def install_assessment(*, derive, lineage, discovery, orchestrator, publication):
    known = lineage()
    if (known.project_id, known.repository) != ("ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0", "maldous/uif"):
        raise ValueError("Wrong UIF account lineage scope")
    owner = OrdinaryRouteOwner(
        Path("/var/lib/uif-stokowski/native-core-workspaces/uif"),
        known.workspace_id, known.project_id, known.repository,
        "7d054c2c37038da8ad6b1723a7a343b0c36cd758", (),
        frozenset({"assess","author","review","publish"}),
    )
    catalogue = OpenRouterCatalogueReader(clock=discovery.clock,
        planner=ProviderCatalogueRefresh("openrouter", 1800), endpoint_batch=16)
    def ordered_due(now):
        due = []
        for key, row in catalogue._models.items():
            if key not in catalogue._fresh_models or key == "openrouter/auto":
                continue
            previous = catalogue._attempts.get(key)
            changed = previous is None or previous[0] != row["model_fingerprint"]
            if not changed and now - previous[1] < (
                catalogue._endpoint_seconds if previous[2] in ("observed", "empty")
                else catalogue._aggregate_seconds
            ):
                continue
            canonical = (row.get("canonical_slug") or "").removesuffix(":free")
            assess_candidate = (key.endswith(":free")
                 and re.search(r"-[0-9]{8}$", canonical) is not None
                 and "text" in (row.get("input_modalities") or ())
                 and "text" in (row.get("output_modalities") or ())
                 and not row.get("exclusion") and not row.get("alias_target"))
            due.append((not assess_candidate, float("-inf") if changed else previous[1], key))
        return [key for _, _, key in sorted(due)[:catalogue._endpoint_batch]]
    catalogue._endpoint_due = ordered_due
    async def initial_snapshot():
        return await asyncio.wait_for(catalogue.read(), timeout=16)
    snapshot = asyncio.run(initial_snapshot())
    release = derive(base=MixedRoutingRelease(discovery,owner), catalogue=catalogue,
                     snapshot=snapshot, now=discovery.clock())
    def assess_worker_pid():
        out = subprocess.run(
            ("/usr/bin/systemctl", "show", "uif1359-openrouter-assess-candidate.service",
             "-p", "MainPID", "--value"),
            env={"PATH":"/usr/bin:/bin", "LANG":"C"},
            capture_output=True, timeout=3, check=True, text=True,
        )
        return int(out.stdout.strip())
    authority=OrdinaryAssessmentAuthority.from_protected_inputs(
        review_config=json.loads(Path("/etc/uif-stokowski/ordinary-openrouter-review.json").read_bytes()),
        review_config_sha256="b08b61fcbbe4d9e02ed87a79672eed5a54c79fec80c0d978d610e43185786e56",
        worker_runtime=Path("/opt/uif-stokowski/uif1359-ordinary-site-fe6dc21/runtime.zip").read_bytes(),
        worker_runtime_sha256="67e18df536600f6127f7c6b2bc849071eb72d5f9d4b925acf1653d7c9e1d2323",
        worker_pid=assess_worker_pid,
    )
    from uif.stokowski_ordinary_assessment_generation import ordinary_assessment
    def refresh_assessment(next_snapshot, now):
        result=derive(base=MixedRoutingRelease(discovery,owner), catalogue=catalogue,
            snapshot=next_snapshot, now=now)
        return tuple(r for r in result.observe_owner.routes if ordinary_assessment(r))
    release=replace(release, refresh_ordinary_assessment=refresh_assessment,
                   ordinary_assessment_authority=authority)
    bind_mixed_routing(release)(orchestrator,publication)
    return len(release.observe_owner.routes)
