"""Pure automatic profile selection producer under existing owner custody.

This proposed applicability policy is NOT adopted by the current owner.
Only an actual independently reviewed unit-source receipt, already bound by
the immutable profile config pin, can carry it. The existing explicit owner
selection remains supported when this producer has no applicable result.
No issue labels, new approval layer, profile default, execution or writes.
"""
import hashlib
import json
import re
from offmenu_profile_selection import (load_profile_config,profile_stage_projection,
    profile_git_readback,build_profile_reservation)
from offmenu_enrollment import referenced
from offmenu_validation_profiles import (declared_path,canonical_path,normalized,PY_TEST,EDGE_TEST,
    authentic_owner,known_environment,hexsha,AUTHORITY,exact_uuid)

# A single concrete reviewable applicability rule, not a current authorization.
# The actual owner may approve it in the same unit-source review already pinned
# by the existing v2 config. Other/absent policy returns no automatic choice;
# existing explicit profile reservation is unchanged.
APPLICABILITY_POLICY={
    "version":"offmenu-owner-profile-applicability/v2",
    "basis":"fresh-current-authenticated-owner-description-and-exact-tracked-scope",
    "python":"unique-qualified-python-family-with-exact-tracked-test-scope",
    "edge_direct":"explicit-isolated-handler-or-direct-source-test",
    "edge_built":"explicit-local-built-worker-test",
    "ambiguity":"retain-existing-explicit-owner-selection",
}

_HISTORICAL=re.compile(r"(?im)^\s*Remaining work from\b")
_DIRECT=re.compile(r"(?i)\b(?:isolated handler|direct (?:source|handler|edge) test|source[- ]import fixture)\b")
_BUILT=re.compile(r"(?i)\b(?:local(?:ly)? built worker|built worker (?:response|test)|build (?:the |a |local )?worker)\b")
_NEGATIVE=re.compile(r"(?i)\b(?:no|do not|don't|without)\s+(?:a |the )?(?:build|built worker|isolated handler|direct source test)\b")

def choose_profile(description,authority,config,reviewed_unit):
    """Return existing qualified profile or None, never a grant.

    Caller supplies actual fresh authenticated source authority, actual owner
    config and independently reviewed unit source. The full owner description
    digest must match authority before inspecting the operative scope language.
    Test paths alone never distinguish direct vs built Edge.
    """
    if not isinstance(reviewed_unit,dict) or reviewed_unit.get("profile_applicability_policy")!=APPLICABILITY_POLICY:
        return None
    if not isinstance(description,str) or not isinstance(authority,dict) or set(authority)!=AUTHORITY or not authentic_owner(authority) or not exact_uuid(authority["issue_id"]) or not isinstance(config,dict):
        return None
    if hashlib.sha256(description.encode()).hexdigest()!=authority.get("description_sha256"):
        return None
    paths=authority.get("paths");profiles=config.get("profiles")
    if not normalized(paths) or not isinstance(profiles,dict):
        return None
    eligible=[]
    for profile,row in profiles.items():
        if not isinstance(row,dict) or set(row)!={"environment_sha256","qualification_receipt_sha256"} or not known_environment(profile,row.get("environment_sha256")) or not hexsha(row.get("qualification_receipt_sha256"),64):
            return None
        matcher=PY_TEST if profile=="python-affected" else EDGE_TEST
        if all(declared_path(path,profile) for path in paths) and any(canonical_path(path) and matcher.fullmatch(path) for path in paths):
            eligible.append(profile)
    if eligible==["python-affected"]:
        # Exact owner-reviewed source scope and typed Python profile family
        # agree. The config already selects the one qualified environment.
        return eligible[0]
    if not eligible or "python-affected" in eligible:
        return None
    operative=_HISTORICAL.split(description,maxsplit=1)[0]
    if _NEGATIVE.search(operative):
        return None
    direct=bool(_DIRECT.search(operative))
    built=bool(_BUILT.search(operative))
    if direct==built: # neither, or conflicting explicit task intent
        return None
    selected="edge-affected" if direct else "edge-built-affected"
    return selected if selected in eligible else None

def prepare_reviewed_profile_reservation(staged,pinned,fresh,enrollment,description):
    """Read exact existing owner-reviewed evidence; produce immutable plan.

    This performs only protected local readback and pure construction. It
    deliberately does not reserve the index, contact the tracker or select a
    different profile if qualification fails. The existing owner caller may
    reserve the returned exact plan under its normal original/effect custody.
    """
    root,cfg,_=load_profile_config(pinned,enrollment)
    # Verify actual unit bytes referenced by the independently reviewed config,
    # not a caller-provided applicability decision or new unrelated file.
    _,unit_raw=referenced(root,enrollment["unit_source_review"])
    def unique(pairs):
        d={}
        for k,v in pairs:
            if k in d:raise ValueError("duplicate owner-reviewed applicability field")
            d[k]=v
        return d
    unit=json.loads(unit_raw,object_pairs_hook=unique)
    _,projection=profile_stage_projection(staged,pinned,fresh)
    profile=choose_profile(description,projection["source_authority"],cfg,unit)
    if profile is None:return None
    readback=profile_git_readback(staged,pinned,fresh,enrollment,owner_selected_profile=profile)
    kwargs={k:readback[k] for k in ("trusted_head","trusted_tree","tracked_test_blobs")}
    return build_profile_reservation(staged,pinned,fresh,enrollment,owner_selected_profile=profile,**kwargs)
