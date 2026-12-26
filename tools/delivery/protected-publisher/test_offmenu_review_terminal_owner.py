"""Synthetic incumbent owner lock/receiver + exact terminal PR observation."""
import copy
import fcntl
import json
import os
from pathlib import Path
import tempfile
import unittest
from test_offmenu_fixture_scope import SCOPE, projected

from custody_receiver import Authority,EnrolledInvocationReceiver
from offmenu_review_terminal import canonical,digest
from offmenu_review_terminal_owner import (prepared_identity,controller_no_review_effect,receiver_no_review_effect,
                                           existing_owner_lock,locked_owner_observation,observe_original_pr)
from offmenu_source_authority import OWNER,URL,project_original
from offmenu_review_receipt import TEAM,PROJECT,REPO as URL_REPO
from offmenu_validation import request_for
from test_offmenu_review_receipt import ReviewTest

REPO='maldous/offmenu'

class OwnerTerminal(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.root=Path(tmp.name)
        self.state=self.root/'state';self.state.mkdir(mode=0o700)
        self.v=self.state/'offmenu-owner-validation';self.v.mkdir(mode=0o700)
        self.claim=self.root/'controller';self.claim.mkdir(mode=0o700);(self.claim/'repository-owner.lock').touch(mode=0o600)
        self.pub=self.root/'pr-receipts';self.pub.mkdir(mode=0o700);(self.pub/'public/offmenu').mkdir(parents=True,mode=0o700)
        self.receiver=EnrolledInvocationReceiver(Authority(self.pub),"fixture-owner",ttl_seconds=120)
        f=ReviewTest();stage,val,_,pinned,_=f.setup_original(next(iter(SCOPE)))
        uid='aaaabbbb-cccc-4ddd-8eee-ffffffffffff';key='UIF-9001'
        stage.update(issue_id=uid,identifier=key,branch='feature/uif-9001-owned',
                     public_branch='feature/uif-9001-'+stage['head'][:12],stage='/fixture/offmenu/outgoing.git')
        auth=dict(owner_id=OWNER,issue_id=uid,team_id=TEAM,project_id=PROJECT,repository=URL,
                  public=True,ordinary_source=True,description_sha256='a'*64,paths=stage['paths'])
        pinned.update(issue_id=uid,identifier=key,branch_name=stage['branch'],source_authority=auth)
        pinned['route'].update(source_owner_id=OWNER,owner_validation_root=str(self.v),staging_url=stage['stage'],source_paths=stage['paths'])
        stage['owner_source_projection']=project_original(stage,pinned,auth)
        request=request_for(stage);val.update(operation_key=request['operation_key'],branch=stage['public_branch'])
        self.stage=stage;self.validation=val;self.auth=auth;self.host='run-'+'2'*16;self.evidence='d'*64
        self.prepared=dict(authority=request['authority'],operation_key=request['operation_key'],original=request['identity'],
                           pr=dict(pr=363,issue=key,base=stage['base'],head=stage['head'],tree=stage['tree'],paths=stage['paths'],
                                   public_branch=stage['public_branch'],branch=stage['public_branch'],awaiting_offmenu_validation=True))
        binding=[stage['run_id'],stage['head'],stage['branch']]
        self.creation=dict(base=stage['base'],binding=binding,body='synthetic original',owner=123,repository=REPO,title='synthetic',tree=stage['tree'])
        self.numbered=dict(base=stage['base'],binding=binding,head=stage['head'],node='PR_fixture',owner=123,tree=stage['tree'])
        self.raw=[canonical(x)+b'\n' for x in (self.prepared,self.creation,self.numbered)]
        self.paths=[self.v/('offmenu-prepared-'+request['operation_key']+'.json'),self.pub/'public/offmenu'/('create-'+stage['head']+'.json'),self.pub/'public/offmenu/363.json']
        for p,raw in zip(self.paths,self.raw):self.put(p,raw)
        self.put(self.v/("offmenu-validation-"+request["operation_key"]+".json"),canonical(request))
        self.put(self.v/("offmenu-validation-"+request["operation_key"]+".receipt.json"),canonical(val))
        self.plan=self.identity();self.key=('github',REPO,stage['run_id'],stage['head'],stage['branch'],'create-ref','refs/heads/'+stage['public_branch'],stage['head'])
        self.receiver.perform(self.key,lambda:None,verify=lambda x:x)
        ctl=self.root/'runtime/src/offmenu/delivery/integration.py';ctl.parent.mkdir(parents=True)
        source=b'''def fingerprint(x):return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(",",":")).encode()).hexdigest()\ndef read_claim(path,root):return json.loads(path.read_bytes())\ndef claim_releasable(x):return x.get("status") in ("prepared","merge-verified")\n'''
        self.put(ctl,source);policy=self.v/'policy.json';self.put(policy,canonical(dict(publisher_owner='fixture-owner',policy_adoption={'owner':'fixture-owner'})))
        enrollment=dict(version=1,validation_root=str(self.v),script_hashes={},runtime=dict(claimRoot=str(self.claim),source=str(self.root/'runtime'),sourceHashes={'src/offmenu/delivery/integration.py':digest(source)}),policy_sha256='b'*64,capacity_policy_sha256='c'*64,
                        policy_material=dict(path=str(policy),sha256=digest(policy.read_bytes())),unit_source_review={},publication_workflow_tree='a'*40)
        self.put(self.v/'enrollment.json',canonical(enrollment));self.remote={};self.calls=[]
    def put(self,p,raw):
        p.write_bytes(raw);p.chmod(0o600)
    def identity(self,raw=None):
        return prepared_identity(self.stage,self.validation,*(raw or self.raw),host_run_id=self.host,host_evidence_sha256=self.evidence)
    def api(self,path,**kw):
        self.calls.append(path);p=self.plan;s=self.stage;e='repos/'+REPO
        v={"user":dict(id=123,login='maldous'),e:dict(full_name=REPO,id=1416253963,private=False,owner={'login':'maldous'},permissions={'push':True},allow_merge_commit=True,delete_branch_on_merge=False),e+'/rules/branches/develop':[],e+'/branches/develop':{'protected':False},
           e+'/pulls/363':dict(number=363,node_id='PR_fixture',user={'id':123},head={'repo':{'full_name':REPO},'ref':p['public_branch'],'sha':p['head']},base={'repo':{'full_name':REPO},'ref':'develop','sha':p['base']},state='open',draft=False,merged_at=None,changed_files=len(s['paths'])),
           e+'/git/commits/'+p['head']:dict(sha=p['head'],tree={'sha':p['tree']},parents=[{'sha':p['base']}]),e+'/git/ref/heads/'+p['public_branch']:{'object':{'sha':p['head']}},e+'/git/ref/heads/develop':{'object':{'sha':p['base']}},e+'/pulls/363/files?per_page=100':[{'filename':x,'status':'modified'} for x in s['paths']],e+'/pulls/363/reviews?per_page=100':[],e+'/pulls/363/comments?per_page=100':[]}
        return copy.deepcopy(self.remote.get(path,v[path]))
    def locked(self):
        return locked_owner_observation(self.stage,self.validation,*self.raw,host_run_id=self.host,host_evidence_sha256=self.evidence,
                    state=self.state,publisher_root=self.pub,receiver=self.receiver,api=self.api,verify_fresh_authority=lambda:self.auth)
    def test_exact_owner_locked_readbacks_no_effect(self):
        result=self.locked();self.assertEqual(result['pr_number'],363);self.assertEqual(result['live_base'],self.plan['base'])
        self.assertEqual(result['public_review_count'],0);self.assertEqual(result['unknown_effect_count'],0)
        self.assertEqual(result['numbered_receipt_sha256'],digest(self.raw[2]));self.assertTrue(result['controller_observation_sha256'])
        self.assertTrue(self.calls);self.assertEqual(self.receiver.inspect(self.key),'settled')
    def test_refuse_original_receipt_or_validation_changes(self):
        for i,key,value in ((0,'operation_key','f'*64),(1,'owner',456),(2,'head','f'*40)):
            raw=list(self.raw);obj=json.loads(raw[i]);obj[key]=value;raw[i]=canonical(obj)
            with self.subTest(i=i),self.assertRaises(ValueError):self.identity(raw)
        self.validation['status']='failed'
        with self.assertRaises(ValueError):self.identity()
    def test_unknown_existing_owner_effect_or_concurrent_lock_holds(self):
        with existing_owner_lock(self.claim):
            with self.assertRaises(BlockingIOError):self.locked()
        pending=self.key[:5]+('merge','unknown')
        self.receiver.reserve(pending)
        with self.assertRaises(ValueError):self.locked()
        self.assertEqual(self.calls,[])
    def test_existing_related_controller_or_material_holds(self):
        p=self.claim/('offmenu-reviewed-'+self.plan['operation_key']+'.json');self.put(p,b'{}')
        with self.assertRaises(ValueError):self.locked()
        p.unlink();d=self.claim/'transaction-partial';d.mkdir()
        with self.assertRaises(ValueError):self.locked()
    def scratch_binding(self):
        return dict(version=4,repository=REPO,pr_number=218,issue_id='11111111-2222-4333-8444-555555555555',
                    owner='fixture-owner',head='9'*40,base='8'*40,tree='7'*40,
                    policy_sha256='6'*64,capacity_policy_sha256='5'*64,validation_operation_key='4'*64,
                    head_branch='feature/uif-9000-'+('9'*12),outputs={'tests/web/fixture.test.mjs':'3'*64},
                    validation_contract=dict(version=1,route='windmill',implementation_actors=['fixture-model'],
                        source_paths=['tests/web/fixture.test.mjs'],receipt_sha256='2'*64,
                        scope_review_sha256=None,policy_adoption_sha256='1'*64))
    def test_binding_only_incumbent_scratch_preserved(self):
        d=self.claim/'.native-owner-call-Ab12xY';d.mkdir(mode=0o700);binding=self.scratch_binding()
        raw=canonical(binding);self.put(d/'binding.json',raw)
        result=self.locked()
        self.assertTrue(result['controller_observation_sha256'])
        self.assertEqual((d/'binding.json').read_bytes(),raw)
        self.assertEqual(list(d.iterdir()),[d/'binding.json'])
        self.assertEqual(self.receiver.inspect(self.key),'settled')

    def test_scratch_target_or_unknown_remains_held(self):
        import shutil
        d=self.claim/'.native-owner-call-Ab12xY'
        cases=[
            ('issue_id',self.plan['issue_id']),('pr_number',self.plan['pr_number']),
            ('head',self.plan['head']),('head_branch',self.plan['public_branch']),
            ('validation_operation_key',self.plan['operation_key']),('owner','foreign-owner'),
            ('version',1),('repository','foreign/repo'),('extra','unknown')]
        for key,value in cases:
            d.mkdir(mode=0o700);b=self.scratch_binding();b[key]=value;self.put(d/'binding.json',canonical(b))
            with self.subTest(key=key),self.assertRaises(ValueError):self.locked()
            shutil.rmtree(d)
        for extra in ('observation-1.json','state.json','unknown.json'):
            d.mkdir(mode=0o700);self.put(d/'binding.json',canonical(self.scratch_binding()));self.put(d/extra,b'{}')
            with self.subTest(extra=extra),self.assertRaises(ValueError):self.locked()
            shutil.rmtree(d)
        d.mkdir(mode=0o700);self.put(d/'binding.json',canonical(self.scratch_binding()))
        # mkdir mode is masked by the runner's private umask; construct
        # the exact unsafe-mode negative explicitly without changing umask.
        d.chmod(0o755)
        self.assertEqual(d.stat().st_mode & 0o777,0o755)
        with self.assertRaises(ValueError):self.locked()
        shutil.rmtree(d);d.mkdir(mode=0o700)
        with self.assertRaises(FileNotFoundError):self.locked()
        self.assertEqual(self.calls,[])

    def test_scratch_binding_mode_exact_and_replacement_held(self):
        import offmenu_review_terminal_owner as mod
        from unittest.mock import patch
        raw=canonical(self.scratch_binding())
        d=self.claim/'.native-owner-call-Ab12xY';d.mkdir(mode=0o700);f=d/'binding.json'
        self.put(f,raw)
        for mode in (0o400,0o700):
            f.chmod(mode)
            with self.subTest(mode=oct(mode)),self.assertRaisesRegex(ValueError,"binding mode differs"):self.locked()
        f.chmod(0o600)
        read=mod.read_private
        moved=self.claim.parent/'moved-old-scratch'
        def replace_after_read(path,*args,**kwargs):
            result=read(path,*args,**kwargs)
            if path==f and not moved.exists():
                d.rename(moved)
                d.mkdir(mode=0o700);self.put(f,raw)
            return result
        with patch.object(mod,"read_private",side_effect=replace_after_read):
            with self.assertRaisesRegex(ValueError,"scratch changed"):self.locked()
        self.assertEqual((moved/'binding.json').read_bytes(),raw)
        self.assertEqual(f.read_bytes(),raw)
        self.assertEqual(self.calls,[])
        self.assertEqual(self.receiver.inspect(self.key),'settled')

    def test_disjoint_scratch_does_not_mask_durable_target_or_receiver(self):
        d=self.claim/'.native-owner-call-Ab12xY';d.mkdir(mode=0o700);self.put(d/'binding.json',canonical(self.scratch_binding()))
        tx=self.claim/'transaction-target';tx.mkdir(mode=0o700)
        b=self.scratch_binding();b['issue_id']=self.plan['issue_id']
        self.put(tx/'binding.json',canonical(b));self.put(tx/'state.json',b'{"status":"merge-verified"}')
        with self.assertRaises(ValueError):self.locked()
        (tx/'state.json').unlink();(tx/'binding.json').unlink();tx.rmdir()
        self.receiver.reserve(self.key[:5]+('merge','unknown'))
        with self.assertRaises(ValueError):self.locked()
        self.assertEqual(self.calls,[])

    def test_remote_wrong_ref_or_review_holds(self):
        e='repos/'+REPO
        self.remote[e+'/git/ref/heads/develop']={'object':{'sha':'f'*40}}
        with self.assertRaises(ValueError):self.locked()
        self.remote.clear();self.remote[e+'/pulls/363/reviews?per_page=100']=[{'id':1}]
        with self.assertRaises(ValueError):self.locked()
        self.remote.clear();self.remote[e+'/pulls/363/comments?per_page=100']=[{'id':1}]
        with self.assertRaises(ValueError):self.locked()

if __name__=='__main__':unittest.main()
