"""Exact incumbent host hook provenance and native-only managed summary."""
import base64,copy,datetime,hashlib,json,runpy,tempfile,unittest
from pathlib import Path
H=Path(__file__).parent
sha=lambda b:hashlib.sha256(b).hexdigest()
enc=lambda x:json.dumps(x,separators=(',',':')).encode()
when=lambda s:(datetime.datetime.fromisoformat(s.replace('Z','+00:00')),0)
UID='72727272-7272-4727-8727-727272727272';KEY='UIF-987654';OWNER='ba297b04-d7be-4b25-b9ae-27cecdf3d411';AUTHOR='run-aa';HOST='run-bb'
class HookSummary(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.svc=Path(self.tmp.name)/'service';self.reg=self.svc/'state/.itervox/repository-routes';self.reg.mkdir(parents=True)
        self.m=runpy.run_path(str(H/'finish-document'));self.m['verify_retained_projection_hook'].__globals__['svc']=self.svc
        self.pinned=dict(issue_id=UID,identifier=KEY,route=dict(key='cix-public-general'),source_authority=dict(owner_id=OWNER))
        self.source=dict(runID=AUTHOR,StartedAt='2026-12-23T10:00:00Z',FinishedAt='2026-12-23T10:00:05Z')
        self.run=dict(runID=HOST,StartedAt='2026-12-23T10:00:10Z',FinishedAt='2026-12-23T10:00:15Z')
        self.proof=dict(head='a'*40,base='b'*40,tree='c'*40)
    def write(self,path,b):path.write_bytes(b);path.chmod(0o600)
    def hookpath(self,run,kind):return self.reg/('retained-projection-hook-'+sha((UID+'\0'+AUTHOR+'\0'+run).encode())+'.'+kind+'.json')
    def test_exact_required_hook_terminal_and_prior_unknown_hold(self):
        plan=dict(version=1,command_sha256=sha(('exec /usr/bin/env -i HOME='+str(self.svc/'home')+' PATH=/usr/bin:/bin LANG=C.UTF-8 '+str(self.svc.parent/'publish-next/finish-document')+' --required-feedback').encode()),script_sha256='86eb06efd3acbd9cf3a1412644eec21e4d96a030f1745e7762609eb1c47c6411',runtime_manifest_sha256='a04c9c598dce31bb3990157368b5595be82c685bf03ea1d95e467b207a4a0a45',timeout_ms=60000,**self.m['_RETAINED_HOOK_DEPENDENCIES'])
        receipt=dict(source_run_id=AUTHOR,proof=self.proof,projection_hook=plan);effective=enc(receipt)
        intent=dict(version=1,phase='retained-author-required-hook-intent',issue_id=UID,identifier=KEY,source_run_id=AUTHOR,host_run_id=HOST,route_key='cix-public-general',**self.proof,projection_receipt_sha256=sha(effective),hook=plan,started_at='2026-12-23T10:00:11Z')
        ir=enc(intent);result=dict(version=1,phase='retained-author-required-hook-completed',intent_sha256=sha(ir),issue_id=UID,source_run_id=AUTHOR,host_run_id=HOST,**self.proof,exit_code=0,finished_at='2026-12-23T10:00:12Z');rr=enc(result);self.run['nativeRetainedProjectionHookSHA256']=sha(rr)
        self.write(self.hookpath(HOST,'intent'),ir);self.write(self.hookpath(HOST,'result'),rr)
        check=lambda candidate: self.m['verify_retained_projection_hook'](self.pinned,self.run,receipt,effective,candidate,when,self.reg)
        check(HOST)
        for field,value in (('command_sha256','0'*64),('script_sha256','0'*64),('runtime_manifest_sha256','0'*64),('historical_launcher_sha256','0'*64),('historical_evidence_index_sha256','0'*64),('timeout_ms',59999),('version',True)):
            changed=dict(receipt,projection_hook=dict(plan,**{field:value}))
            with self.assertRaises(SystemExit):self.m['verify_retained_projection_hook'](self.pinned,self.run,changed,effective,HOST,when,self.reg)
        for edits in (dict(exit_code=1),dict(exit_code=False),dict(head='d'*40),dict(intent_sha256='0'*64),dict(finished_at='2026-12-23T10:00:16Z')):
            bad=enc(dict(result,**edits));self.write(self.hookpath(HOST,'result'),bad);self.run['nativeRetainedProjectionHookSHA256']=sha(bad)
            with self.assertRaises(SystemExit):check(HOST)
        self.write(self.hookpath(HOST,'result'),rr);self.run['nativeRetainedProjectionHookSHA256']=sha(rr)
        self.write(self.hookpath('run-cc','intent'),ir)
        with self.assertRaises(SystemExit):check('run-cc')
        self.hookpath('run-cc','intent').unlink();check(HOST)
        self.hookpath(HOST,'result').unlink()
        with self.assertRaises(SystemExit):check(HOST)
        with self.assertRaises(SystemExit):self.m['verify_retained_projection_hook'](self.pinned,self.run,dict(source_run_id=AUTHOR,proof=self.proof),effective,HOST,when,self.reg)
    def test_native_summary_same_actor_and_exact_original_body_only(self):
        header='> **Synthesized handoff** — the agent exited successfully without writing its handoff deliverable. The orchestrator captured the session summary instead (spec F2: updating shared state is part of the definition of done).\n\n';body='## Itervox Agent Session — '+KEY+'\n\nExact session summary.';raw=(header+body+'\n').encode();self.proof['handoff_sha256']=sha(raw)
        self.write(self.reg/('handoff-'+sha((UID+'\0'+AUTHOR).encode())+'.json'),enc(dict(issue_id=UID,run_id=AUTHOR,sha256=sha(raw),contents=base64.b64encode(raw).decode())))
        question=dict(QueuedAt='2026-12-23T10:00:04Z',QuestionCommentID='question')
        observations=[dict(id='prior',at='2026-12-23T09:59:00Z',body_sha256='a'*64,question=False),dict(id='summary',at='2026-12-23T10:00:04Z',body_sha256=sha((body+'\n\n<!-- itervox:managed -->').encode()),question=False,managed_summary=True,author_id_sha256=sha(OWNER.encode())),dict(id='question',at='2026-12-23T10:00:05Z',body_sha256='b'*64,question=True,author_id_sha256=sha(OWNER.encode()))]
        verify=lambda rows:self.m['verify_retained_projection_comments'](self.pinned,self.source,question,rows,self.proof,self.reg,when,False)
        verify(observations)
        for idx,updates in ((1,dict(body_sha256='0'*64)),(1,dict(author_id_sha256='0'*64)),(2,dict(author_id_sha256='0'*64)),(0,dict(at='2026-12-23T10:00:04Z')),(1,dict(at='2026-12-23T10:00:07Z')),(1,dict(managed_summary=False)),(2,dict(id='other'))):
            bad=copy.deepcopy(observations);bad[idx].update(updates)
            with self.assertRaises(SystemExit):verify(bad)
        with self.assertRaises(SystemExit):verify(observations+[dict(id='reply',at='2026-12-23T10:00:08Z',body_sha256='0'*64,question=False)])
        verify(observations)
if __name__=='__main__':unittest.main()
