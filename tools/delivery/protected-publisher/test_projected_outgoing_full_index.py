"""Real disposable cross-database Git proof, no patch normalization."""
import hashlib,os,pathlib,runpy,subprocess,tempfile,unittest
import test_retained_author_projection as fixture
sha=lambda b:hashlib.sha256(b).hexdigest()
class FullIndexProjection(unittest.TestCase):
    def setUp(self):
        self.f=fixture.RetainedAuthorProjection();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.root=self.f.bare.parent.parent.parent
        self.stage=self.root/'outgoing.git'
        subprocess.run(['git','clone','--bare','--shared','-q',str(self.f.bare),str(self.stage)],env=self.f.env,check=True)
        def git(repo,*a):return subprocess.check_output(['git','--git-dir='+str(repo),*a],env=self.f.env)
        self.git=git;self.git(self.f.bare,'config','core.abbrev','7');self.git(self.stage,'config','core.abbrev','9')
        self.proof=self.f.proof;self.pinned=self.f.pinned;self.pinned['route']['key']='cix-public'
        self.run=dict(nativeCommittedStageRecovery=True,nativeCommittedStageSourceRunID=self.f.source)
        self.receipt=dict(phase='committed-author-source-projected-after-develop-advance',source_run_id=self.f.source,proof=self.proof)
        self.raw=self.git(self.f.bare,'diff','--binary','--no-ext-diff','--no-textconv','--no-renames',self.proof['base'],self.proof['tree'],'--')
        self.proof['patch_sha256']=sha(self.raw)
        self.verify=runpy.run_path(str(pathlib.Path(__file__).parent/'finish-document'))['verify_projected_outgoing_patch']
    def invoke(self,proof=None,receipt=None,raw=None,stage=None):
        return self.verify(self.pinned,self.run,self.stage if stage is None else stage,
            self.proof if proof is None else proof,self.receipt if receipt is None else receipt,self.raw if raw is None else raw)
    def test_adaptive_oid_lengths_differ_but_full_index_and_actual_objects_match(self):
        other=self.git(self.stage,'diff','--binary','--no-ext-diff',self.proof['base'],self.proof['head'])
        self.assertNotEqual(sha(other),sha(self.raw))
        self.invoke()
    def test_changed_base_tree_blob_path_and_raw_archive_refused(self):
        for field,value in (('base',self.f.plan['old_base']),('head',self.f.plan['original_author_head']),('tree',self.f.plan['old_base_tree'])):
            proof=dict(self.proof,**{field:value});receipt=dict(self.receipt,proof=proof)
            with self.subTest(field=field),self.assertRaises((SystemExit,subprocess.CalledProcessError)):self.invoke(proof=proof,receipt=receipt)
        def tree(rows):return self.f.git('mktree',data=rows).decode().strip()
        blob=self.f.git('hash-object','-w','--stdin',data=b'different blob\n').strip()
        for path in (b'a',b'changed-path'):
            t=tree(b'100644 blob '+blob+b'\t'+path+b'\n')
            h=self.f.git('commit-tree',t,'-p',self.proof['base'],data=b'changed\n').decode().strip()
            proof=dict(self.proof,head=h,tree=t);receipt=dict(self.receipt,proof=proof)
            with self.assertRaises(SystemExit):self.invoke(proof=proof,receipt=receipt)
        with self.assertRaises(SystemExit):self.invoke(raw=self.raw+b' ')
    def test_different_diff_flags_or_forged_projection_phase_refused(self):
        self.git(self.stage,'config','diff.noprefix','true')
        with self.assertRaises(SystemExit):self.invoke()
        self.git(self.stage,'config','--unset','diff.noprefix');self.invoke()
        with self.assertRaises(SystemExit):self.invoke(receipt=dict(self.receipt,phase="committed-author-stage-authority-corrected"))
        with self.assertRaises(SystemExit):self.invoke(receipt=dict(self.receipt,phase="offmenu-committed-original-projected-after-develop-advance"))
