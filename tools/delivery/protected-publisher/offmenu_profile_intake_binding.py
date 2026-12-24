"""Dormant root intake digest binder for future independent v2 owner enrollment.

Root receipt bytes are deliberately not accessible to this process. The
authenticated root owner separately runs the fixed root-only readback tool and
the existing independent owner review pins the resulting digest projection.
Neither caller JSON nor a matching candidate manifest grants authorization.
"""
import hashlib,json
from offmenu_validation_profiles import need

# Actual authenticated root owner read-only terminal job 0548 produced these
# exact 677 output bytes; never substitute a reserialization from this object.
ROOT_INTAKE_PROJECTION_SHA256="fbf85eb18377afe3cdfaf5b6ed0261cf3d7a5f15aff58027e8085a39b07e4a97"
ROOT_INTAKE_READBACK_JOB_ID="uif-offmenu-nonweb-intake-independent-readback-20261224-0548"
ROOT_INTAKE_PROJECTION={
    "version":"offmenu-nonweb-owner-intake-verification/v1",
    "artifact_intake_receipt_sha256":"ba2ce88c98565b59c2c21a3404c45e629574dc6fd3b15e2170935145b9755d0c",
    "root_job_id":"uif-offmenu-nonweb-inert-complete-20261224-0543",
    "qualification_manifest_sha256":"40bcc705e4517c89582f8b33841d3fc0df6a58ac9600fae09b15a5451dc6403e",
    "artifact_lock_sha256":"44db740b570ea691624f0aef634988d3aee0d513ca2457bd9c42184944f60b0b",
    "artifact_count":90,"bytes":159736102,
    "host_profile_source_sha256":"9703a2cfa8713092522c24efd8fa35e7bed98fab5400b668432f388ccbc9f1a4",
    "runtime_source_sha256":"9f48165dc8b2dd242bc1e76d3dcb90abd42069e051e6df59ceb6f98998736dc5",
    "no_execution":True,"no_activation":True,
}


def verify_profile_intake_projection(config,root_projection_raw,*,independently_reviewed_unit):
    """Check actual root-owner-returned projection against independent owner review.

    `independently_reviewed_unit` is the existing actual separately reviewed
    owner unit receipt, loaded by protected owner from its own reviewed
    enrollment, not generated from this helper or a model payload. Its future
    v2 schema must explicitly pin both receipt and actual projection bytes.
    Current v1 cannot satisfy this distinct prospective owner enrollment.
    """
    def unique(pairs):
        value={}
        for k,v in pairs:need(k not in value,"duplicate root projection field");value[k]=v
        return value
    need(type(root_projection_raw) is bytes and 0<len(root_projection_raw)<=8192,"root projection extent")
    projection=json.loads(root_projection_raw,object_pairs_hook=unique)
    need(type(projection) is dict and set(projection)==set(ROOT_INTAKE_PROJECTION)
         and all(type(projection[k]) is type(v) and projection[k]==v for k,v in ROOT_INTAKE_PROJECTION.items()),
         "actual owner root intake projection differs")
    digest=hashlib.sha256(root_projection_raw).hexdigest()
    need(len(root_projection_raw)==677 and digest==ROOT_INTAKE_PROJECTION_SHA256,
         "actual independent root terminal projection bytes differ")
    keys=("artifact_intake_receipt_sha256","qualification_manifest_sha256","artifact_lock_sha256",
          "host_profile_source_sha256","runtime_source_sha256")
    need(type(independently_reviewed_unit) is dict and
         independently_reviewed_unit.get("root_intake_verification_sha256")==digest and
         independently_reviewed_unit.get("root_intake_readback_job_id")==ROOT_INTAKE_READBACK_JOB_ID and
         all(config.get(k)==independently_reviewed_unit.get(k)==projection[k] for k in keys),
         "independent current owner intake enrollment absent or differs")
    return projection["artifact_intake_receipt_sha256"]
