"""Generated from the reviewed standing owner binding."""
from pathlib import Path
from uif.handoff_store import require
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint, native_owner_ports

def build_ports(*, unit, stage):
    require((unit, stage) == ('stokowski-foo.service', 'uif1313-normal-local-authority-7d054c2'), "ordinary_owner_runtime_release_binding")
    return native_owner_ports(admission=OwnerEndpoint(Path('/run/uif-1348-7cf1f8ae/control/admission.sock'), 983),
        completion=OwnerEndpoint(Path('/run/uif-1348-7cf1f8ae/control/completion.sock'), 983),
        release_sha256='4f8391e0f79888112ca018ec0a04bf2dd4a157c73cda36c916a775e235d36491', reviewer=OwnerEndpoint(Path('/run/uif-1348-7cf1f8ae/reviewer/review.sock'), 883), admission_timeout=60, candidate_batch=True)
