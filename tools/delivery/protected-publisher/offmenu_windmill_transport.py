"""Narrow owner-only stock Windmill API transport; no credential discovery.

Compatible with Windmill 1.850.0 OpenAPI. An already approved scoped token is
injected by the protected owner; the model and worker never see it.
"""
import json
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
from offmenu_validation import WRAPPER, SCRIPT, INNER, MAX, require, uuid

ORIGIN = "https://windmill.aldous.info/api/w/foo"
SCOPES = ("jobs:run:scripts:"+WRAPPER, "jobs:read:"+WRAPPER)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Transport:
    def __init__(self, token, *, script_hashes, opener=None):
        require(isinstance(token,str) and 0<len(token)<=4096 and token.strip()==token
                and not any(c.isspace() for c in token),"owner transport token unavailable")
        require(isinstance(script_hashes,dict) and set(script_hashes)=={WRAPPER,SCRIPT,INNER}
                and all(isinstance(v,str) and v for v in script_hashes.values()),"approved owner script revisions")
        self._hashes=dict(script_hashes)
        self._token=token
        self._opener=opener if opener is not None else build_opener(ProxyHandler({}),_NoRedirect())

    def _request(self, method, path, *, args=None, expected=200):
        require(path.startswith("/") and not path.startswith("//"),"fixed Windmill path")
        req=Request(ORIGIN+path,data=None if args is None else json.dumps(args,separators=(",",":")).encode(),
                    headers={"Authorization":"Bearer "+self._token,"Content-Type":"application/json",
                             "Accept":"application/json, text/plain"},method=method)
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
                and set(args)=={"action","original","operation_id"}
                and args["action"] in ("run","status"),"fixed wrapper submission")
        require((args["action"]=="run" and uuid(job_id)) or
                (args["action"]=="status" and (job_id is None or uuid(job_id))),"fixed original job identity")
        suffix="?job_id="+job_id if job_id else ""
        reply=self._request("POST","/jobs/run/p/"+WRAPPER+suffix,args=args,expected=201)
        result=reply.decode("ascii").strip()
        require(uuid(result) and (job_id is None or result==job_id),"Windmill original job UUID changed")
        return result

    def get_job(self,job_id,*,path,parent=None):
        require(uuid(job_id) and path in (WRAPPER,SCRIPT,INNER) and
                (parent is None or uuid(parent)),"exact original readback identity")
        raw=self._request("GET","/jobs_u/get/"+job_id+"?no_logs=true&no_code=true")
        body=json.loads(raw)
        require(isinstance(body,dict) and body["id"]==job_id and body["script_path"]==path
                and body.get("script_hash")==self._hashes[path]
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
