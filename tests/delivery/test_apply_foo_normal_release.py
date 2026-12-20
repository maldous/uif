import contextlib
from copy import deepcopy
from hashlib import sha256
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import stat
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
SPEC=importlib.util.spec_from_file_location('normal_release',ROOT/'tools/delivery/apply_foo_normal_release.py')
M=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(M)
SPEC=importlib.util.spec_from_file_location('normal_renderer',ROOT/'tools/delivery/render_foo_dynamic_release.py')
R=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(R)


class NormalBootstrapTests(unittest.TestCase):
    def fixtures(self,root):
        stage=root/'stage';(stage/'workflow').mkdir(parents=True);selector=root/'selection.json'
        workflow=b'{\n  "agent":{"max_concurrent_agents":64},\n  "projects":[\n    {\n      "name": "UIF",\n      "paused": false\n    },\n    {"name":"Other","paused":true}\n  ]\n}\n'
        path=str(stage/'workflow/workflow.yaml')
        launcher=("if _CHash.sha256(_CRaw(Path("+repr(path)+"), 4*1024*1024)).hexdigest() != '"+M.digest(workflow)+"':\n    raise SystemExit(78)\n").encode()
        selected=M.canonical({'schema':'uif.stokowski-commissioned-normal/1','unit':'stokowski-foo.service','stage':str(stage),'mode':'normal','launcher_sha256':M.digest(launcher),'protected':'unchanged'})
        targets={'workflow':stage/'workflow/workflow.yaml','launcher':stage/'launch.py','selector':selector}
        before={'workflow':workflow,'launcher':launcher,'selector':selected}
        after={'workflow':R.render_uif_cap(workflow)}
        after['launcher']=R.bind_workflow_pin(launcher,workflow,after['workflow'],path)
        value=json.loads(selected);value['launcher_sha256']=M.digest(after['launcher']);after['selector']=M.canonical(value)
        meta={'uid':0,'gid':0,'mode':0o444,'acl':None}
        files=[]
        for name,target in targets.items():
            target.write_bytes(before[name]);files.append({'name':name,'target':str(target),'before_sha256':M.digest(before[name]),'after_sha256':M.digest(after[name]),'metadata':meta})
        rows=[(row,targets[row['name']],before[row['name']],after[row['name']]) for row in files]
        pool={'global_cap':64,'global_running':0,'global_available':64,'projects':[{'name':'UIF','cap':None,'paused':True,'running':0,'available':0},{'name':'Other','cap':None,'paused':True,'running':0,'available':0}]}
        baseline={'schema':'uif.foo-normal-bootstrap-baseline/1','pool':pool,
                  'native':{'holds':{'held_sha256':'original','retry_sha256':'retry-original','pool_sha256':M.digest(M.canonical(pool))},'workflows':{'file_sha256':M.digest(workflow)}},
                  'auxiliary':{unit:{'identity':unit} for unit in M.AUXILIARY_UNITS}}
        return stage,selector,rows,baseline

    def test_paired_cap_only_preserves_originals_and_other_projects(self):
        with tempfile.TemporaryDirectory() as temp:
            stage,selector,rows,baseline=self.fixtures(Path(temp));n=SimpleNamespace(STAGE=stage,UNIT='stokowski-foo.service')
            M.verify_cap_pair(n,rows)
            post=M.expected_native(baseline,rows,'apply')
            self.assertEqual(post['holds']['held_sha256'],'original')
            self.assertEqual(post['holds']['retry_sha256'],'retry-original')
            self.assertNotEqual(post['holds']['pool_sha256'],baseline['native']['holds']['pool_sha256'])
            self.assertEqual(M.expected_native(baseline,rows,'rollback'),baseline['native'])
            self.assertEqual(baseline['pool']['global_cap'],64)
            enabled=deepcopy(baseline);enabled['pool']['projects'][0]['paused']=False
            with self.assertRaises(ValueError):M.expected_native(enabled,rows,'apply')
            bad=list(rows);row,path,old,new=bad[0];doc=json.loads(new);doc['agent']['max_concurrent_agents']=1
            bad[0]=(row,path,old,M.canonical(doc))
            with self.assertRaises(ValueError):M.verify_cap_pair(n,bad)

    def test_real_install_rollback_flow_preserves_pauses_and_auxiliary_roles(self):
        self._run_install_flow(interrupt_public=False)

    def test_terminal_before_public_readback_interruption_reconciles_without_restart(self):
        self._run_install_flow(interrupt_public=True)

    def _run_install_flow(self, *, interrupt_public):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);stage,selector,rows,baseline=self.fixtures(root)
            bundle=root/'bundle';bundle.mkdir()
            baseline_path=root/'baseline.json';baseline_path.write_bytes(M.canonical(baseline));baseline_pin=M.digest(baseline_path.read_bytes())
            manifest_pin='a'*64;operation='b'*64;process={'MainPID':'321','InvocationID':'previous'};calls=[]
            def read(path,**kwargs):return Path(path).read_bytes()
            def record(path,value):
                require_not=not path.exists();self.assertTrue(require_not)
                path.write_bytes(M.canonical(value))
            def replace(path,value,meta):path.write_bytes(value)
            def live(expected):
                self.assertEqual(expected['holds']['held_sha256'],'original')
                self.assertEqual(expected['workflows']['file_sha256'],M.digest((stage/'workflow/workflow.yaml').read_bytes()))
                cap=next(p for p in json.loads((stage/'workflow/workflow.yaml').read_bytes())['projects'] if p['name']=='UIF').get('max_concurrent')
                pool=deepcopy(baseline['pool']);pool['projects'][0]['cap']=cap
                self.assertEqual(expected['holds']['pool_sha256'],M.digest(M.canonical(pool)))
                return expected['holds']
            n=SimpleNamespace(STAGE=stage,SELECTION=selector,UNIT='stokowski-foo.service',read=read,record=record,replace=replace,
                              protected_parents=lambda _:None,metadata=lambda _:{'uid':0,'gid':0,'mode':0o444,'acl':None},process=lambda:dict(process),live=live)
            def command(argv,**kwargs):
                calls.append(argv)
                if argv[1]=='stop':process.update(MainPID='0',InvocationID='')
                else:process.update(MainPID='654',InvocationID='replacement'+str(len(calls)))
                return SimpleNamespace(returncode=0)
            real_fstat=os.fstat
            def fstat(fd):
                if os.readlink('/proc/self/fd/'+str(fd)).endswith('/normal-bootstrap/lock'):
                    return SimpleNamespace(st_uid=0,st_mode=stat.S_IFREG|0o600,st_nlink=1)
                return real_fstat(fd)
            argv=['installer','--bundle',str(bundle),'--manifest-sha256',manifest_pin,'--baseline',str(baseline_path),'--baseline-sha256',baseline_pin,'--operation-id',operation,'--action','apply']
            with contextlib.ExitStack() as stack:
                stack.enter_context(patch.object(M,'native_helper',return_value=n))
                stack.enter_context(patch.object(M,'load_bundle',return_value=({'mode':'cap-only'},rows)))
                stack.enter_context(patch.object(M,'role_identity',side_effect=lambda unit:baseline['auxiliary'][unit]))
                stack.enter_context(patch.object(M.os,'geteuid',return_value=0))
                stack.enter_context(patch.object(M.os,'fstat',side_effect=fstat))
                stack.enter_context(patch.object(M.subprocess,'run',side_effect=command))
                stack.enter_context(patch('sys.argv',argv))
                if interrupt_public:
                    with patch.object(M,'publish_readback',side_effect=OSError('simulated-publication-interruption')):
                        with contextlib.redirect_stdout(io.StringIO()):
                            with self.assertRaises(OSError):M.main()
                    self.assertEqual(len(calls),2)
                    public=selector.parent/'normal-bootstrap'/(operation+'.apply.readback.json')
                    self.assertFalse(public.exists())
                with contextlib.redirect_stdout(io.StringIO()) as output:M.main()
                self.assertEqual(json.loads(output.getvalue())['status'],'installed-paused-cap')
                self.assertEqual(len(calls),2)
                self.assertTrue((selector.parent/'normal-bootstrap'/(operation+'.apply.readback.json')).exists())
                self.assertEqual(json.loads((stage/'workflow/workflow.yaml').read_bytes())['projects'][0]['max_concurrent'],1)
                argv[-1]='rollback'
                original_at=argv.index('--operation-id')+1;argv[original_at]='c'*64
                with contextlib.redirect_stdout(io.StringIO()):
                    with self.assertRaises(ValueError):M.main()
                self.assertEqual(len(calls),2)
                argv[original_at]=operation
                with contextlib.redirect_stdout(io.StringIO()) as output:M.main()
                self.assertEqual(json.loads(output.getvalue())['status'],'rolled-back-paused-cap')
                for _,path,before,_ in rows:self.assertEqual(path.read_bytes(),before)
                self.assertEqual(len(calls),4)
                # Same-original terminal reread never repeats stop/start.
                with contextlib.redirect_stdout(io.StringIO()):M.main()
                self.assertEqual(len(calls),4)


if __name__=='__main__':unittest.main()
