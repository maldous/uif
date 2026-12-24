"""Read distinct v2 owner enrollment without modifying incumbent web v1.

The separately authenticated owner produces these reviewed bytes. Route pin
and config hash must already be the reviewed generation, and all references
are existing private readbacks, not generated from a candidate descriptor.
"""
import json
from pathlib import Path
from offmenu_enrollment import load_enrollment,referenced,private_json,read_private
from offmenu_profile_selection import load_profile_config,raw_sha,_read
from offmenu_profile_intake_binding import verify_profile_intake_projection
from offmenu_validation_profiles import need,hexsha,fingerprint

FIELDS={"version","validation_root","script_hashes","runtime","policy_sha256",
        "capacity_policy_sha256","policy_material","unit_source_review","publication_workflow_tree",
        "owner_profile_config_sha256","root_intake_projection","profile_qualification_receipts"}

def load_profile_enrollment(state,pinned):
    web=load_enrollment(state)
    root=Path(web["validation_root"]);route=pinned["route"];pin=route.get("owner_profile_config_sha256")
    need(hexsha(pin,64) and route.get("owner_validation_root")==str(root),"exact v2 reviewed owner pin absent")
    # Separate immutable generation, not a mutation of enrollment.json.
    en,_=_read(root,"offmenu-profile-enrollment-"+pin+".json")
    need(set(en)==FIELDS and en["version"]==2 and en["validation_root"]==str(root)
         and en["owner_profile_config_sha256"]==pin,"separate owner profile enrollment differs")
    for key in ("policy_sha256","capacity_policy_sha256","policy_material","publication_workflow_tree"):
        need(en[key]==web[key],"v2 profile must preserve existing owner policy")
    _,cfg,_=load_profile_config(pinned,en)
    _,unit_raw=referenced(root,en["unit_source_review"]);unit=json.loads(unit_raw)
    need(unit.get("version")==2 and unit.get("source")=="current-deployed-source-review"
         and unit.get("script_hashes")==en["script_hashes"] and unit.get("child_unit_rule")=="morgan-check-sha256-offmenu-operation-index-24"
         and isinstance(unit.get("review_evidence_id"),str) and bool(unit["review_evidence_id"]),
         "actual independently reviewed v2 helper and unit identity absent")
    for kind in ("helper","wrapper"):
        _,raw=referenced(root,unit[kind+"_source"])
        need(raw_sha(raw)==cfg[kind+"_source_sha256"],"profile actual reviewed script bytes differ")
    _,projection=referenced(root,en["root_intake_projection"])
    need(verify_profile_intake_projection(cfg,projection,independently_reviewed_unit=unit)==cfg["artifact_intake_receipt_sha256"],"actual independently reviewed root intake differs")
    refs=en["profile_qualification_receipts"]
    need(type(refs) is dict and set(refs)==set(cfg["profiles"]) and unit.get("profile_qualification_receipts")=={p:r["sha256"] for p,r in refs.items()},"actual selected profile qualification set differs")
    for profile,ref in refs.items():
        _,raw=referenced(root,ref);receipt=json.loads(raw);approved=cfg["profiles"][profile]
        need(raw_sha(raw)==approved["qualification_receipt_sha256"]
             and receipt.get("profile")==profile and receipt.get("environment_sha256")==approved["environment_sha256"]
             and receipt.get("qualification_manifest_sha256")==cfg["qualification_manifest_sha256"]
             and bool(receipt.get("review_evidence_id")),"actual reviewed environment qualification differs")
    return en,unit

def profile_unit_identity(enrollment,unit,request,terminal):
    from offmenu_owner_flow import _reserve
    root=Path(enrollment["validation_root"])
    _,raw=referenced(root,enrollment["unit_source_review"])
    need(json.loads(raw)==unit and unit["child_unit_rule"]=="morgan-check-sha256-offmenu-operation-index-24","profile reviewed helper generation changed")
    host=terminal["host"];body=terminal["body"];op=request["operation_id"]
    need(terminal["receipt_sha256"]==fingerprint(host) and host["job_id"]==request["host_job_id"]
         and host["unit"]=="uif-foo-"+raw_sha(request["host_job_id"].encode())+".service"
         and [x["argv"] for x in body["steps"]]==request["commands"] and len(body["setup_steps"])==1,"actual fixed profile terminal unit differs")
    units=[host["unit"]]+["morgan-check-"+raw_sha(("offmenu-"+op+str(i)).encode())[:24]+".service"
                          for i in range(1+len(body["steps"]))]
    proof=dict(operation_key=request["operation_key"],terminal_sha256=terminal["receipt_sha256"],actual_status_job=terminal["child_id"],review_sha256=enrollment["unit_source_review"]["sha256"],units=units,source="current-deployed-source-review")
    _reserve(root/("offmenu-validation-"+request["operation_key"]+"-units.json"),proof)
    return dict(units=units,source=proof["source"],evidence_sha256=fingerprint(proof))
