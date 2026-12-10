import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import os
import contextlib
import io
import subprocess

ROOT=Path(__file__).resolve().parents[2]
SPEC=importlib.util.spec_from_file_location('apply_dynamic',ROOT/'tools/delivery/apply_foo_dynamic_release.py')
M=importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)


class BoundedInstallerTests(unittest.TestCase):
    def state(self):
        return {'queued':[], 'projects':[{'name':'project','paused':True,'counts':{'tracked_tasks':0,'queued':0}}],
                'pool':{'global_running':0,'projects':[{'name':'project','running':0}]},
                'running':[dict(project_name='project',issue_identifier='TEST-1',issue_id='synthetic-issue',
                                session_id='synthetic-session',status='settling',state_name='assess')],
                'retrying':[dict(project_name='project',issue_id='synthetic-retry',issue_identifier='TEST-2',attempt=3,error='paused')]}

    def test_exact_original_digests_and_zero_real_reservations(self):
        baseline=M.held(self.state())
        self.assertEqual(baseline['actual_reservations'],0)
        self.assertNotIn('synthetic-session',json.dumps(baseline))
        state=self.state();state['running'][0]['session_id']='different'
        self.assertNotEqual(M.held(state),baseline)
        for mutate in (lambda s:s['projects'][0].update(paused=False),
                       lambda s:s.update(queued=[{}]),
                       lambda s:s['running'][0].update(status='running'),
                       lambda s:s['projects'][0]['counts'].update(tracked_tasks=1),
                       lambda s:s['pool'].update(global_running=1),
                       lambda s:s['pool']['projects'][0].update(running=1)):
            state=self.state();mutate(state)
            with self.assertRaises(ValueError): M.held(state)

    def test_cold_rollback_requires_same_original_acknowledged_stop(self):
        previous={'manifest_sha256':'m','baseline_sha256':'b','holds':M.held(self.state())}
        self.assertEqual(M.acknowledged_recovery(previous,'m','b','0',True),previous['holds'])
        for manifest,baseline,pid,stop in [('other','b','0',True),('m','other','0',True),
                                          ('m','b','12',True),('m','b','0',False)]:
            with self.assertRaises(ValueError):
                M.acknowledged_recovery(previous,manifest,baseline,pid,stop)

    def test_alive_unhealthy_successor_rollback_requires_bound_acknowledgments(self):
        previous={'manifest_sha256':'m','baseline_sha256':'b','holds':M.held(self.state())}
        current={'MainPID':'12','InvocationID':'bound'}
        started={'process':dict(current)}
        self.assertEqual(M.bound_successor_recovery(previous,started,'m','b',current,True,True),previous['holds'])
        for replacement,files,stop in [({'MainPID':'13','InvocationID':'other'},True,True),(current,False,True),(current,True,False)]:
            with self.assertRaises(ValueError):
                M.bound_successor_recovery(previous,started,'m','b',replacement,files,stop)

    def test_simulated_broken_boot_cold_rollback_restores_partial_install(self):
        self._simulate_broken_boot(alive=False)

    def test_simulated_alive_broken_ui_rolls_back_only_bound_successor(self):
        self._simulate_broken_boot(alive=True)

    def _simulate_broken_boot(self, *, alive):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary); stage=root/'stage'; journal=root/'journal';journal.mkdir()
            (stage/'workflow').mkdir(parents=True)
            (stage/'workflow/workflow.yaml').write_bytes(b'workflow')
            (stage/'retained-startup.json').write_bytes(b'retained')
            baseline={'schema':'uif.foo-dynamic-baseline/1','holds':M.held(self.state()),'unit':{},
                      'roster':{},'workflows':{'file_sha256':M.digest(b'workflow'),'retained_startup_sha256':M.digest(b'retained')}}
            raw=json.dumps(baseline).encode(); baseline_path=root/'baseline.json';baseline_path.write_bytes(raw)
            operation='a'*64; manifest='b'*64; baseline_pin=M.digest(raw)
            previous={'manifest_sha256':manifest,'baseline_sha256':baseline_pin,'holds':baseline['holds']}
            (journal/(operation+'.apply.intent.json')).write_text(json.dumps(previous))
            (journal/(operation+'.apply.stopped.json')).write_text('{}')
            rows=[]
            for number,current in enumerate((b'new',b'new') if alive else (b'new',b'old')):
                path=stage/('member'+str(number)+'.py');path.write_bytes(current)
                meta=M.metadata(path)
                effect={'member':path.name,'before_sha256':M.digest(b'old'),'after_sha256':M.digest(b'new'),
                        'before_metadata':meta,'after_metadata':meta}
                rows.append((effect,path,b'new',b'old'))
            process={'MainPID':'321' if alive else '0','InvocationID':'broken-successor' if alive else ''}; calls=[]
            if alive:
                (journal/(operation+'.apply.files.json')).write_text(json.dumps({'manifest_sha256':manifest}))
                (journal/(operation+'.apply.started.json')).write_text(json.dumps({'process':dict(process)}))
            def command(argv,**kwargs):
                calls.append(argv)
                if argv==['/usr/bin/systemctl','stop',M.UNIT]:
                    process.update(MainPID='0',InvocationID='')
                if argv==['/usr/bin/systemctl','start',M.UNIT]:
                    process.update(MainPID='123',InvocationID='replacement')
                return SimpleNamespace(returncode=0)
            def restored_live(*args):
                self.assertEqual(process['MainPID'],'123','Broken successor UI must not gate rollback')
                return baseline['holds']
            original_read=M.read; original_fstat=os.fstat
            def test_read(path,**kwargs):
                kwargs['root']=False
                return original_read(path,**kwargs)
            def test_fstat(fd):
                if os.readlink('/proc/self/fd/'+str(fd))==str(journal/'lock'):
                    return SimpleNamespace(st_uid=0,st_mode=0o600)
                return original_fstat(fd)
            argv=['installer','--action','rollback','--bundle',str(root),'--manifest-sha256',manifest,
                  '--baseline',str(baseline_path),'--baseline-sha256',baseline_pin,'--operation-id',operation]
            with contextlib.ExitStack() as stack:
                for name,value in {'JOURNAL':journal,'STAGE':stage}.items():stack.enter_context(patch.object(M,name,value))
                stack.enter_context(patch.object(M,'bundle',return_value=rows))
                stack.enter_context(patch.object(M,'protected_sources',return_value={}))
                stack.enter_context(patch.object(M,'protected_parents',return_value=None))
                stack.enter_context(patch.object(M,'read',side_effect=test_read))
                stack.enter_context(patch.object(M,'process',side_effect=lambda:dict(process)))
                stack.enter_context(patch.object(M,'unit',return_value={}))
                stack.enter_context(patch.object(M,'roster_readback',return_value={}))
                stack.enter_context(patch.object(M,'live',side_effect=restored_live))
                stack.enter_context(patch.object(M.os,'geteuid',return_value=0))
                stack.enter_context(patch.object(M.os,'fstat',side_effect=test_fstat))
                stack.enter_context(patch.object(M.subprocess,'run',side_effect=command))
                stack.enter_context(patch('sys.argv',argv))
                with contextlib.redirect_stdout(io.StringIO()) as output:M.main()
                self.assertEqual(json.loads(output.getvalue())['status'],'rolled-back-paused')
                self.assertTrue(all(path.read_bytes()==b'old' for _,path,_,_ in rows))
                # Receipt-only repeat cannot re-enter start or reapply writes.
                with contextlib.redirect_stdout(io.StringIO()):M.main()
                self.assertEqual(len(calls),2 if alive else 1)

    def test_model_rotation_and_typed_provider_hold_are_not_wiring_regression(self):
        prior={'native_listener':{'role':'native','uid':1000},'runtime_bound':True,
               'provider_wiring':['codex','cloudflare'],'provider_holds':[],
               'roster_sha256':'old-membership','configured_roster_count':2}
        later=dict(prior,roster_sha256='new-membership',configured_roster_count=8,provider_holds=['cloudflare'])
        self.assertTrue(M.startup_compatible(prior,later)['membership_may_change'])
        with self.assertRaisesRegex(ValueError,'source wiring disappeared'):
            M.startup_compatible(prior,dict(later,provider_wiring=['codex']))
        with self.assertRaisesRegex(ValueError,'listener binding changed'):
            M.startup_compatible(prior,dict(later,native_listener={'role':'other'}))
        with self.assertRaisesRegex(ValueError,'runtime did not bind'):
            M.startup_compatible(prior,dict(later,runtime_bound=False))

    def test_manifest_cannot_select_unrelated_privileged_targets(self):
        for name in ('/etc/passwd','package/../../etc/passwd','package/evil.py',
                     'package/stokowski_cloudflare/receiver.py','assess/../launch.py','unit.conf'):
            with self.subTest(name=name):
                with self.assertRaises(ValueError): M.target(name)
        self.assertEqual(M.target('package/stokowski_native_provider_runner.py'),M.PACKAGE/'stokowski_native_provider_runner.py')

    def test_detached_workspace_preparer_has_one_exact_package_target(self):
        member='package/stokowski_cloudflare/native_workspace_preparation.py'
        self.assertEqual(M.target(member),M.PACKAGE/'stokowski_cloudflare/native_workspace_preparation.py')
        for adjacent in ('package/native_workspace_preparation.py',
                         'package/stokowski_cloudflare/native_workspace_preparation_extra.py',
                         'package/stokowski_cloudflare/native_workspace_preparation.py.bak',
                         'package/other/native_workspace_preparation.py',
                         'package/stokowski_cloudflare/../native_workspace_preparation.py',
                         'package/stokowski_cloudflare//native_workspace_preparation.py',
                         'package/stokowski_cloudflare/native_workspace_observer.py'):
            with self.subTest(member=adjacent):
                with self.assertRaisesRegex(ValueError,'unsupported fixed release member'):
                    M.target(adjacent)

    def test_bundle_hashes_buffer_payload_and_rollback_without_effects(self):
        with tempfile.TemporaryDirectory() as temp:
            directory=Path(temp)
            effects=[]
            for member,prior,after in [('launch.py',b'# old\n',b'# new\n'),
                                       ('selection.json',b'{}',b'{"new":1}'),
                                       ('assess/ordinary_assessment_site.optional-v9.py',None,b'# site\n')]:
                for side,body in [('forward',after),('rollback',prior)]:
                    if body is not None:
                        p=directory/side/member;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(body)
                effects.append(dict(member=member,target=str(M.target(member)),
                                    before_sha256=M.digest(prior) if prior is not None else None,
                                    after_sha256=M.digest(after),
                                    before_metadata={'uid':0,'gid':0,'mode':0o444,'acl':None} if prior is not None else None,
                                    after_metadata={'uid':0,'gid':1000 if member.startswith('assess/') else 0,
                                                    'mode':0o440 if member.startswith('assess/') else 0o444,'acl':None}))
            manifest=json.dumps(dict(schema='uif.foo-dynamic-release/1',installed=False,state_effects=False,effects=effects)).encode()
            (directory/'manifest.json').write_bytes(manifest)
            rows=M.bundle(directory,M.digest(manifest))
            self.assertEqual(len(rows),3)
            (directory/'forward/launch.py').write_bytes(b'# altered')
            self.assertEqual(rows[0][2],b'# new\n')
            with self.assertRaises(ValueError): M.bundle(directory,M.digest(manifest))
