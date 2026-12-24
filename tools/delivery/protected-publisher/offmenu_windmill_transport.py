"""Narrow owner-only stock Windmill API transport; no credential discovery.

Compatible with Windmill 1.850.0 OpenAPI. An already approved scoped token is
injected by the protected owner; the model and worker never see it.
"""
import json
import os
import stat
from pathlib import Path
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
from offmenu_validation import WRAPPER, SCRIPT, INNER, MAX, require, uuid
from offmenu_source_authority import verify_projection
from offmenu_toolchain_continuation import OLD_HASHES

ORIGIN = "https://windmill.aldous.info/api/w/foo"
# Identify this machine client truthfully, per Cloudflare's Browser Integrity
# Check guidance. This is not a browser impersonation or a policy exemption.
USER_AGENT = "UIF-OffMenu-Owner-Validator/1.0"
SCOPES = ("jobs:run:scripts:"+WRAPPER, "jobs:read:"+WRAPPER)
# Existing owner-only credential directory; never copy the historical broad
# Windmill, root or connector token. The dedicated owner-issued token is stored
# once by the authorized owner in this exact protected location, not an env var.
OWNER_KEY_ROOT = Path("/home/user/.config/uif")
OWNER_KEY_NAME = "offmenu-validator-delivery"


def owner_token():
    """Load only the exact dedicated owner file, without printing or exporting.

    Issuer scope/workspace verification belongs to the approved owner setup;
    absence never implies authorization to discover another credential.
    """
    root=OWNER_KEY_ROOT
    info=root.lstat()
    require(root.resolve()==root and stat.S_ISDIR(info.st_mode) and info.st_uid==os.geteuid()
            and stat.S_IMODE(info.st_mode)==0o700,"owner credential directory")
    dfd=os.open(root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
    try:
        fd=os.open(OWNER_KEY_NAME,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,dir_fd=dfd)
        with os.fdopen(fd,"rb") as file:
            info=os.fstat(file.fileno())
            require(stat.S_ISREG(info.st_mode) and info.st_uid==os.geteuid() and info.st_nlink==1
                    and stat.S_IMODE(info.st_mode)==0o400 and 16<=info.st_size<=4097,"dedicated owner credential file")
            raw=file.read(4098)
            require(len(raw)==info.st_size,"dedicated owner credential changed")
            token=raw.decode("ascii").removesuffix("\n")
            require(16<=len(token)<=4096 and not any(c.isspace() or ord(c)<33 or ord(c)>126 for c in token),
                    "dedicated owner credential shape")
            return token
    finally:os.close(dfd)



class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Transport:
    _script_path = SCRIPT

    @classmethod
    def from_owner_file(cls,*,script_hashes,opener=None):
        return cls(owner_token(),script_hashes=script_hashes,opener=opener)

    def __init__(self, token, *, script_hashes, opener=None):
        require(isinstance(token,str) and 0<len(token)<=4096 and token.strip()==token
                and not any(c.isspace() for c in token),"owner transport token unavailable")
        require(isinstance(script_hashes,dict) and set(script_hashes)=={WRAPPER,self._script_path,INNER}
                and all(isinstance(v,str) and v for v in script_hashes.values()),"approved owner script revisions")
        self._hashes=dict(script_hashes)
        self._token=token
        self._observed={}
        self._opener=opener if opener is not None else build_opener(ProxyHandler({}),_NoRedirect())

    def _request(self, method, path, *, args=None, expected=200):
        require(path.startswith("/") and not path.startswith("//"),"fixed Windmill path")
        req=Request(ORIGIN+path,data=None if args is None else json.dumps(args,separators=(",",":")).encode(),
                    headers={"Authorization":"Bearer "+self._token,"Content-Type":"application/json",
                             "Accept":"application/json, text/plain","User-Agent":USER_AGENT},method=method)
        # urllib does not auto-retry; redirect and proxy disabled to prevent
        # scope credential egress. Never expose response error content.
        try:
            with self._opener.open(req,timeout=10) as reply:
                require(reply.status==expected,"Windmill response status")
                raw=reply.read(MAX+1)
                require(len(raw)<=MAX,"Windmill response extent")
                return raw
        except Exception:
            raise RuntimeError("Windmill original outcome unavailable; reconcile only") from None

    def run_script(self,path,args,*,job_id=None):
        require(path==WRAPPER and isinstance(args,dict)
                and set(args) in ({"action","original","operation_id"},{"action","original","operation_id","authority"},{"action","original","operation_id","authority","continuation"})
                and args["action"] in ("run","status"),"fixed wrapper submission")
        if "authority" in args:verify_projection(args["original"],args["authority"])
        require((args["action"]=="run" and uuid(job_id)) or
                (args["action"]=="status" and (job_id is None or uuid(job_id))),"fixed original job identity")
        suffix="?job_id="+job_id if job_id else ""
        reply=self._request("POST","/jobs/run/p/"+WRAPPER+suffix,args=args,expected=201)
        result=reply.decode("ascii").strip()
        require(uuid(result) and (job_id is None or result==job_id),"Windmill original job UUID changed")
        return result

    def _qualify(self,body,job_id,path,parent,*,hashes=None):
        hashes=self._hashes if hashes is None else hashes
        require(isinstance(body,dict) and body["id"]==job_id and body["script_path"]==path
                and body.get("script_hash")==hashes[path]
                and body["job_kind"]=="script" and body.get("parent_job")==parent
                and body.get("workspace_id","foo")=="foo"
                and body["permissioned_as"]=="u/admin","original owner child identity")
        if body["type"]=="QueuedJob":
            return dict(job_id=job_id,path=path,status="pending")
        require(body["type"]=="CompletedJob" and body["success"] is True
                and body["canceled"] is False and body["is_skipped"] is False
                and body.get("deleted") is not True and body.get("is_retry") is not True
                and isinstance(body.get("args"),dict) and isinstance(body.get("result"),dict),
                "original completed owner job failed, absent or truncated")
        return dict(job_id=job_id,path=path,status="success",args=body["args"],result=body["result"])

    def get_job(self,job_id,*,path,parent=None):
        return self._get_job(job_id,path=path,parent=parent,hashes=self._hashes,observed=self._observed)

    def get_prior_toolchain_job(self,job_id,*,path,parent=None):
        """Exact existing old-generation observations; never a submission."""
        if not hasattr(self,"_prior_observed"):self._prior_observed={}
        return self._get_job(job_id,path=path,parent=parent,hashes=OLD_HASHES,observed=self._prior_observed)

    def get_reconciliation_parent(self,request,reservation,*,action):
        """Only exact observed original RUN or independently reserved STATUS.

        The dedicated token still reads only the wrapper path. The prior RUN
        inner evidence is supplied separately by the existing authenticated root
        owner, never queried through an expanded external scope.
        """
        from offmenu_status_reconciliation import (CURRENT_HASHES,OBSERVATION_GENERATION,
                                                  RESERVATION_VERSION,reconciliation_reservation)
        from offmenu_validation import fingerprint,wrapper_args
        require(action in ("run","status") and reservation["version"]==RESERVATION_VERSION
                and reservation["operation_key"]==request["operation_key"]
                and reservation["old_run_job_id"]==request["wrapper_job_id"]
                and reservation["generation_sha256"]==fingerprint(OBSERVATION_GENERATION)
                and reservation["host_job_id"]==request["host_job_id"],"exact reconciliation parent request")
        stage=dict(request["identity"],route_key="offmenu",identifier=request["authority"]["identifier"],
                   handoff_sha256=request["authority"]["handoff_sha256"],owner_source_projection=request["authority"])
        old_status=dict(operation_key=request["operation_key"],sequence=0,job_id=reservation["old_status0_job_id"])
        require(reservation==reconciliation_reservation(stage,request,old_status,OBSERVATION_GENERATION),
                "deterministic exact reconciliation STATUS reservation")
        job_id=request["wrapper_job_id"] if action=="run" else reservation["job_id"]
        require(uuid(job_id),"exact reconciliation parent UUID")
        hashes=OLD_HASHES if action=="run" else CURRENT_HASHES
        raw=self._request("GET","/jobs_u/get/"+job_id+"?no_logs=true&no_code=true")
        body=json.loads(raw);outer=self._qualify(body,job_id,WRAPPER,None,hashes=hashes)
        if outer["status"]=="pending":return None
        require(outer["args"]==wrapper_args(request,action),"exact reconciliation outer arguments")
        children=outer["result"].get("observed")
        require(type(children) is list and len(children)==(1 if action=="run" else 2),
                "exact reconciliation bounded child observation")
        child=outer["result"].get("project_checks_job_id")
        middle=self._qualify(children[0],child,SCRIPT,job_id,hashes=hashes)
        require(middle["status"]=="success" and middle["args"]==request[action],"exact reconciliation child")
        if action=="status":
            inner=middle["result"].get("windmill_job_id")
            checked=self._qualify(children[1],inner,INNER,child,hashes=hashes)
            require(checked["status"]=="success","exact reconciliation root status")
        # Return only existing owner-authenticated bounded outer projection
        # and its embedded child observations; no logs, code or raw token.
        projected=dict(id=job_id,script_path=WRAPPER,script_hash=hashes[WRAPPER],job_kind="script",
                       parent_job=None,workspace_id="foo",permissioned_as="u/admin",type="CompletedJob",
                       success=True,canceled=False,is_skipped=False,args=outer["args"],result=outer["result"])
        return [projected,*children]

    def _get_job(self,job_id,*,path,parent,hashes,observed):
        require(uuid(job_id) and path in (WRAPPER,self._script_path,INNER) and
                (parent is None or uuid(parent)),"exact original readback identity")
        if path!=WRAPPER:
            # No external read beyond the dedicated token's exact scope.
            # Only bounded observations returned by the verified wrapper
            # parent in this continuation are available.
            require((job_id,path,parent) in observed,"owner-internal child observation absent")
            return observed[(job_id,path,parent)]
        require(parent is None,"unexpected wrapper parent")
        raw=self._request("GET","/jobs_u/get/"+job_id+"?no_logs=true&no_code=true")
        body=json.loads(raw)
        outer=self._qualify(body,job_id,path,parent,hashes=hashes)
        if outer["status"]=="pending":return outer
        result=dict(outer["result"])
        children=result.pop("observed",None)
        action=result.get("action")
        require(action in ("run","status") and type(children) is list and len(children)==(1 if action=="run" else 2),
                "fixed owner-internal child observation missing")
        middle_id=result.get("project_checks_job_id")
        require(uuid(middle_id),"owner-internal child identity")
        middle=self._qualify(children[0],middle_id,self._script_path,job_id,hashes=hashes)
        require(middle["status"]=="success","owner internal pending child cannot certify completion")
        additions={(middle_id,self._script_path,job_id):middle}
        if action=="status":
            inner_id=middle["result"].get("windmill_job_id")
            require(uuid(inner_id),"owner-internal root child identity")
            inner=self._qualify(children[1],inner_id,INNER,middle_id,hashes=hashes)
            require(inner["status"]=="success","owner internal root child pending")
            additions[(inner_id,INNER,middle_id)]=inner
        for key,value in additions.items():
            require(key not in observed or observed[key]==value,"owner-internal child observation changed")
        observed.update(additions)
        return dict(outer,result=result)
