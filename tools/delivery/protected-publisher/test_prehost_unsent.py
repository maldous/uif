"""Exact known prehost disk refusal is not a failed-model replay."""
import hashlib,json,runpy,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).parent
sha=lambda b:hashlib.sha256(b).hexdigest()
class PrehostUnsent(unittest.TestCase):
    def setUp(self):
        self.m=runpy.run_path(str(ROOT/'finish-document'));self.fn=self.m['native_unsent_continuation'];self.g=self.fn.__globals__
        root=Path(self.enterContext(tempfile.TemporaryDirectory()));self.reg=root/'state/repository-routes';self.reg.mkdir(parents=True,mode=0o700);(root/'logs').mkdir()
        self.enterContext(patch.dict(self.g,state=root/'state',svc=root))
        uid='72727272-7272-4727-8727-727272727272';key='UIF-90000';branch='feature/uif-90000-fixture'
        self.launch=dict(run_id='run-abc',command_sha256='a'*64,profile='fixture',backend='opencode',host='local',session='ses_new')
        self.pinned=dict(issue_id=uid,identifier=key,branch_name=branch,route={'key':'offmenu'},source_authority={'ordinary_source':True,'public':True},native_launch=self.launch)
        self.old=dict(Identifier=key,runID='run-abc',SessionID='run-abc',Status='failed',nativeOriginalRunID='run-abc',StartedAt='2026-12-23T01:00:00Z',FinishedAt='2026-12-23T01:00:01Z',nativeProviderProfile='fixture',Backend='opencode',WorkerHost='local',branchName=branch,TurnCount=0,TotalTokens=0,InputTokens=0,OutputTokens=0,repositoryRoute=dict(self.pinned,native_launch={k:v for k,v in self.launch.items() if k!='session'}))
        self.run=dict(Identifier=key,runID='run-def',nativeOriginalRunID='run-abc',Status='succeeded',nativeVerifiedUnsent=True,TurnCount=1,agentSessionID='ses_new')
        self.key=sha(uid.encode());self.history=root/'logs/history.json';self.write(self.history,[self.old,self.run])
        self.receipt=dict(issue_id=uid,run_id='run-abc',command_sha256='a'*64,launcher_sha256='b'*64,model_config_sha256='c'*64,head='d'*40,reason='daemon-prehost-prompt-file-refused',evidence_sha256='')
        self.diagnostic='time=2026-12-23T01:00:00.5Z level=WARN msg="worker: turn failed" issue_id='+uid+' issue_identifier='+key+' turn=1 error='+json.dumps('turn 1: agent: prompt file: write: write /tmp/itervox-prompt-73: no space left on device')
        self.model=self.reg/('model-turn-'+self.key+'-fixture.json')
        self.model_data=dict(issue_id=uid,run_id='run-def',role_original_run='run-def',role='edit',role_profile='fixture',stage='',session='',turn=1,phase='finished',exit=0,launcher_sha256='b'*64,config_sha256='c'*64,stream_sha256='d'*64)
        self.write(self.model,self.model_data)
    def write(self,p,data):
        p.write_bytes(json.dumps(data).encode());p.chmod(0o600)
    def proof(self,diagnostic=None,old=None,reason=None):
        receipt=dict(self.receipt,reason=reason or self.receipt['reason'])
        raw=json.dumps(dict(native_authority='existing-daemon-prehost-failure',receipt=receipt,history=old or self.old,diagnostic=diagnostic or self.diagnostic)).encode()
        f=self.reg/('pre-model-unsent-evidence-'+self.key+'.txt');f.write_bytes(raw);f.chmod(0o600)
        final=dict(receipt,evidence_sha256=sha(raw))
        self.write(self.reg/('pre-model-unsent-'+self.key+'.json'),final)
        self.write(self.reg/('pre-model-unsent-consumed-'+self.key+'.json'),dict(final,continuation_run_id=self.run['runID']))
    def verify(self):return self.fn(self.pinned,self.run,self.launch)
    def test_prompt_and_workspace_exact_proofs_and_old_no_model(self):
        self.proof();self.assertTrue(self.verify())
        branch=self.pinned['branch_name'];body="worktree: add: exit status 128: Preparing worktree (new branch '"+branch+"')\nerror: unable to write file x\nfatal: Could not reset index file to revision 'HEAD'."
        diagnostic=self.diagnostic.split(' level=WARN')[0]+' level=WARN msg="worker: workspace setup failed" issue_id='+self.pinned['issue_id']+' issue_identifier='+self.pinned['identifier']+' error='+json.dumps(body)
        self.proof(diagnostic=diagnostic,reason='daemon-prehost-workspace-setup-refused');self.assertTrue(self.verify())
        self.proof(diagnostic=diagnostic.replace('error: unable','warning: unable'),reason='daemon-prehost-workspace-setup-refused')
        with self.assertRaises(SystemExit):self.verify()
        self.proof()
        for x in (self.diagnostic.replace('no space left on device','permission denied'),self.diagnostic.replace('01:00:00.5Z','01:00:09Z'),self.diagnostic.replace('turn=1','turn=2')):
            self.proof(diagnostic=x)
            with self.assertRaises(SystemExit):self.verify()
        self.proof();self.write(self.model,dict(self.model_data,run_id='run-abc'))
        with self.assertRaises(SystemExit):self.verify()
        self.write(self.model,dict(self.model_data,config_sha256='f'*64))
        with self.assertRaises(SystemExit):self.verify()
    def test_old_verdict_or_other_history_never_authorizes(self):
        self.proof(old=dict(self.old,CommentCount=1))
        with self.assertRaises(SystemExit):self.verify()
        self.proof();self.write(self.history,[self.old,dict(self.run,runID='run-zzz'),self.run])
        with self.assertRaises(SystemExit):self.verify()
