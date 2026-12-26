"""Synthetic authority for the existing, offline receipt tests."""
from offmenu_source_authority import IDENTITY, OWNER, TEAM, PROJECT, URL, fingerprint
SCOPE = {
    "cefa6f67-3694-4bf6-b7bf-2bddc4c8fa9e": ("UIF-1614", ("scripts/mobile-preflight.mjs","tests/web/mobile-preflight.test.mjs")),
    "b882a9d0-8c1c-4a70-94cb-4308b8c55cb3": ("UIF-1611", ("apps/web/src/recall-scope-model.js","tests/web/recall-scope-model.test.mjs")),
}

def projected(stage):
    stage.setdefault("handoff_sha256","d"*64)
    auth=dict(owner_id=OWNER,issue_id=stage["issue_id"],team_id=TEAM,project_id=PROJECT,repository=URL,
              public=True,ordinary_source=True,description_sha256="a"*64,paths=list(stage["paths"]))
    stage["owner_source_projection"]=dict({k:stage[k] for k in IDENTITY},identifier=stage["identifier"],
        version="offmenu-original-ordinary-source/v1",handoff_sha256=stage["handoff_sha256"],
        source_authority=auth,source_authority_sha256=fingerprint(auth))
    return stage
