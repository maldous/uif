"""Distinct v2 owner transport through the existing scoped wrapper token.

No new credential/scope. This exact original's independently reviewed profile
selection/index and request are inputs from the protected owner, never from a
worker. Child observations are consumed from the verified parent, not via a
broader jobs:read grant. Old web transport and generation access stay separate.
"""
from pathlib import Path
from offmenu_windmill_transport import Transport,owner_token
from offmenu_validation_profiles import WRAPPER,SCRIPT,INNER,need,wrapper_profile_args
from offmenu_profile_owner import status_uuid
from offmenu_profile_selection import _read,raw_json

class ProfileTransport(Transport):
    _script_path=SCRIPT

    @classmethod
    def from_owner_file(cls,*,request,root,script_hashes,opener=None):
        return cls(owner_token(),request=request,root=root,script_hashes=script_hashes,opener=opener)

    def __init__(self,token,*,request,root,script_hashes,opener=None):
        super().__init__(token,script_hashes=script_hashes,opener=opener)
        need(request.get("version")=="offmenu-validation-request/v2","exact v2 original request")
        self._request_record=request
        self._root=Path(root)
        self._operation_key=request["operation_key"]

    def _action_for(self,job_id):
        request=self._request_record;key=self._operation_key
        saved,raw=_read(self._root,"offmenu-validation-"+key+".json")
        need(saved==request and raw==raw_json(request),"exact reserved original profile")
        if job_id==request["wrapper_job_id"]:
            return "run"
        # Existing deterministic contiguous status records, not a time loop or
        # arbitrary UUID lookup. Stop at the first unreserved original.
        for sequence in range(10000):
            expected=status_uuid(key,sequence)
            name=f"offmenu-validation-{key}-status-{sequence}.json"
            try:record,_=_read(self._root,name)
            except FileNotFoundError:break
            need(record==dict(operation_key=key,sequence=sequence,job_id=expected),"retained profile status reservation differs")
            if job_id==expected:return "status"
        raise ValueError("unreserved profile wrapper original")

    def run_script(self,path,args,*,job_id=None):
        need(path==WRAPPER and job_id is not None,"fixed v2 wrapper original")
        action=self._action_for(job_id)
        need(args==wrapper_profile_args(self._request_record,action),"exact retained v2 wrapper args")
        raw=self._request("POST","/jobs/run/p/"+WRAPPER+"?job_id="+job_id,args=args,expected=201)
        need(raw.decode("ascii").strip()==job_id,"profile wrapper original job UUID differs")
        return job_id

    def get_job(self,job_id,*,path,parent=None):
        if path==WRAPPER:
            action=self._action_for(job_id)
            result=super().get_job(job_id,path=path,parent=parent)
            if result["status"]=="success":
                need(result["args"]==wrapper_profile_args(self._request_record,action)
                     and result["result"].get("version")=="offmenu-native-validation/2"
                     and result["result"].get("action")==action
                     and result["result"].get("operation_key")==self._operation_key,
                     "actual retained v2 wrapper observation differs")
            return result
        # Only parent-derived authenticated observations available in memory.
        need(path in (SCRIPT,INNER),"foreign profile child path")
        return super().get_job(job_id,path=path,parent=parent)

    def get_prior_toolchain_job(self,*args,**kwargs):
        raise ValueError("v1 prior generation unavailable in v2 transport")
    def get_reconciliation_parent(self,*args,**kwargs):
        raise ValueError("v1 reconciliation unavailable in v2 transport")
