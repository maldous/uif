"""Exact read-only original/candidate refs, tree/patch and intervening history."""
import copy,hashlib,os,runpy,subprocess,tempfile,unittest
from pathlib import Path
H=Path(__file__).parent
sha=lambda b:hashlib.sha256(b).hexdigest()
class RetainedAuthorProjection(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name);uid='72727272-7272-4727-8727-727272727272';self.source='run-aa';self.host='run-bb'
        self.bare=root/'issues'/sha(uid.encode())/'.bare';self.bare.parent.mkdir(parents=True)
        self.env=dict(PATH='/usr/bin:/bin',GIT_CONFIG_GLOBAL='/dev/null',GIT_CONFIG_NOSYSTEM='1',GIT_AUTHOR_NAME='test',GIT_COMMITTER_NAME='test',GIT_AUTHOR_EMAIL='test@example.invalid',GIT_COMMITTER_EMAIL='test@example.invalid')
        subprocess.run(['git','init','--bare','-q',str(self.bare)],env=self.env,check=True)
        def tree(content,other):
            a=self.git('hash-object','-w','--stdin',data=content).strip();b=self.git('hash-object','-w','--stdin',data=other).strip()
            return self.git('mktree',data=b'100644 blob '+a+b'\ta\n100644 blob '+b+b'\tb\n').decode().strip()
        def commit(t,parent=None):return self.git('commit-tree',t,*(['-p',parent] if parent else []),data=b'test\n').decode().strip()
        oldtree=tree(b'old\n',b'before\n');old=commit(oldtree);author=commit(tree(b'new\n',b'before\n'),old);newbase=commit(tree(b'old\n',b'after\n'),old);newtree=tree(b'new\n',b'after\n');head=commit(newtree,newbase)
        self.patch=self.git('diff','--binary','--no-ext-diff','--no-textconv','--no-renames',old,author,'--')
        self.plan=dict(shape='old-single-parent',old_base=old,old_base_tree=oldtree,retained_head=author,retained_tree=self.git('rev-parse',author+'^{tree}').decode().strip(),retained_base=old,new_base=newbase,new_tree=newtree,patch_sha256=sha(self.patch),scope_sha256='a'*64,original_author_head=author,handoff_sha256='b'*64)
        self.proof=dict(head=head,base=newbase,tree=newtree,patch_sha256=sha(self.patch),handoff_sha256='b'*64)
        for name,value in [('original/'+self.source,author),('tree/'+self.source,self.plan['retained_tree']),('candidate/'+self.host,head)]:self.git('update-ref','refs/itervox/retained-author-'+name,value)
        self.pinned=dict(issue_id=uid,route={'root':str(root)},source_authority={'paths':['a']})
        self.verify=runpy.run_path(str(H/'finish-document'))['verify_retained_projection_git']
    def git(self,*args,data=None):return subprocess.run(['git','--git-dir='+str(self.bare),*args],input=data,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=self.env,check=True).stdout
    def check(self):return self.verify(self.pinned,{},self.source,self.plan,self.proof,self.patch,candidate_run=self.host)
    def test_exact_original_then_reject_each_identity_scope_patch(self):
        self.assertEqual(self.check(),['a'])
        for key,value in [('retained_head','0'*40),('old_base_tree','0'*40),('original_author_head','0'*40),('new_tree','0'*40),('patch_sha256','0'*64)]:
            old=self.plan[key];self.plan[key]=value
            with self.assertRaises((SystemExit,subprocess.CalledProcessError)):self.check()
            self.plan[key]=old
        self.pinned['source_authority']['paths']=['b']
        with self.assertRaises((SystemExit,subprocess.CalledProcessError)):self.check()
        self.pinned['source_authority']['paths']=['a']
        self.assertEqual(self.check(),['a'])
        self.git('update-ref','refs/itervox/retained-author-candidate/'+self.host,self.plan['retained_head'])
        with self.assertRaises((SystemExit,subprocess.CalledProcessError)):self.check()
    def test_intervening_touch_and_revert_is_not_disjoint(self):
        old=self.plan['old_base'];author=self.plan['original_author_head']
        touched=self.git('commit-tree',self.plan['retained_tree'],'-p',old,data=b'touched source\n').decode().strip()
        reverted=self.git('commit-tree',self.git('rev-parse',self.plan['new_base']+'^{tree}').decode().strip(),'-p',touched,data=b'reverted source and independent change\n').decode().strip()
        head=self.git('commit-tree',self.plan['new_tree'],'-p',reverted,data=b'projected source\n').decode().strip()
        self.plan['new_base']=reverted;self.proof.update(base=reverted,head=head)
        self.git('update-ref','refs/itervox/retained-author-candidate/'+self.host,head)
        with self.assertRaises(SystemExit):self.check()

if __name__=='__main__':unittest.main()
