import contextlib
from copy import deepcopy
import importlib.util
import io
import json
import os
from pathlib import Path
import sqlite3
import stat
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
SPEC=importlib.util.spec_from_file_location('coupled_release',ROOT/'tools/delivery/apply_foo_coupled_release.py')
M=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(M)
META={'uid':0,'gid':1000,'mode':0o440,'acl':None}

class CoupledTests(unittest.TestCase):
    def test_unchanged_prerequisites_preserve_inode_and_mtime_in_both_directions(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'immutable';path.write_bytes(b'exact')
            row={'before_metadata':META,'after_metadata':META}
            n=SimpleNamespace(read=lambda p,**kw:p.read_bytes(),metadata=lambda p:META,
                              replace=lambda *a:self.fail('immutable prerequisite rewritten'))
            before=path.stat()
            for direction in ('apply','rollback'):M.write_files(n,[(row,path,b'exact',b'exact')],direction)
            self.assertEqual((path.stat().st_ino,path.stat().st_mtime_ns),(before.st_ino,before.st_mtime_ns))

    def test_role_projection_preserves_semicolons_and_rejects_wrong_active_command(self):
        fields={'ExecStart':"{ path=/usr/bin/python3 ; argv[]=/usr/bin/python3 -c import os; print(1); print(2) ; ignore_errors=no ; start_time=x ; }",
                'User':'uif-review','Group':'1000','WorkingDirectory':'/','DropInPaths':'','FragmentPath':'/unit','UMask':'0022','Restart':'on-failure',
                'MainPID':'123','InvocationID':'original','ActiveState':'active'}
        with patch.object(M.subprocess,'run',return_value=SimpleNamespace(stdout='\n'.join(k+'='+v for k,v in fields.items()))):
            value=M.role(M.REVIEW_UNIT)
        self.assertIn('print(2)',value['effective_unit']['ExecStart'][1])
        manifest={'expected_effective_units':{M.REVIEW_UNIT:deepcopy(value['effective_unit'])}}
        M.verify_roles(manifest,{M.REVIEW_UNIT:value},'apply',{})
        value['effective_unit']['ExecStart'][1]='old-but-active-command'
        with self.assertRaisesRegex(ValueError,'effective role'):M.verify_roles(manifest,{M.REVIEW_UNIT:value},'apply',{})

    def test_retained_payloads_and_authority_originals_detect_semantic_drift(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);ledger=root/'ledger';ledger.write_text('{"issue_id":"original","receipt":"accepted"}\n')
            stage=root/'stage';stage.mkdir();(stage/'retained-startup.json').write_text('{"retry":87}')
            workspace=root/'workspaces/UIF-100';(workspace/'.stokowski').mkdir(parents=True)
            settlement=workspace/'.stokowski/settlement.json';settlement.write_text('{"status":"settling","operation":"one"}')
            database=root/'authority.sqlite';con=sqlite3.connect(database)
            con.execute('CREATE TABLE originals(issue_id TEXT, receipt TEXT)');con.execute('INSERT INTO originals VALUES (?,?)',('original','accepted'));con.commit();con.close()
            cases=[{'issue_id':'original','identifier':'UIF-100'}]
            n=SimpleNamespace(STAGE=stage,read=lambda p,**kw:p.read_bytes())
            with patch.object(M,'RETAINED_ROOT',root/'workspaces'),patch.object(M,'CORE_LEDGER',ledger),patch.object(M,'DATABASE',database):
                expected=M.retained_snapshot(n,cases);baseline={'retained_cases':cases,'retained':expected}
                M.verify_retained(n,baseline)
                # Unrelated rows are not the retained original.
                con=sqlite3.connect(database);con.execute('INSERT INTO originals VALUES (?,?)',('unrelated','other'));con.commit();con.close()
                M.verify_retained(n,baseline)
                settlement.write_text('{"operation":"one", "status":"settling"}')
                M.verify_retained(n,baseline)
                for path,changed in ((settlement,b'{"status":"settling","operation":"other"}'),(stage/'retained-startup.json',b'{"retry":88}'),(ledger,b'{"issue_id":"original","receipt":"changed"}\n')):
                    original=path.read_bytes();path.write_bytes(changed)
                    with self.assertRaisesRegex(ValueError,'retained settlement'):M.verify_retained(n,baseline)
                    path.write_bytes(original)
                con=sqlite3.connect(database);con.execute('UPDATE originals SET receipt=? WHERE issue_id=?',('changed','original'));con.commit();con.close()
                with self.assertRaisesRegex(ValueError,'retained settlement'):M.verify_retained(n,baseline)
                con=sqlite3.connect(database);con.execute('UPDATE originals SET receipt=? WHERE issue_id=?',('accepted','original'));con.execute('CREATE TABLE new_originals(issue_id TEXT)');con.execute('INSERT INTO new_originals VALUES (?)',('original',));con.commit();con.close()
                with self.assertRaisesRegex(ValueError,'retained settlement'):M.verify_retained(n,baseline)

    def test_full_apply_qualified_restart_and_alive_unhealthy_rollback(self):
        self.run_flow(restarted=True)

    def test_cold_partial_start_rollback_preserves_original(self):
        self.run_flow(cold=True)

    def test_prestart_verification_failure_never_starts_partial_release(self):
        self.run_flow(prestart_failure=True)

    def test_normal_protocol_rows_refuse_changed_bootstrap_original(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'authority.sqlite';connection=sqlite3.connect(path);connection.close()
            with patch.object(M,'DATABASE',path):
                before=M.normal_rows()
                connection=sqlite3.connect(path);connection.execute('CREATE TABLE normal_deliveries(original TEXT)');connection.commit();connection.close()
                self.assertEqual(before,M.normal_rows())
                connection=sqlite3.connect(path);connection.execute("INSERT INTO normal_deliveries VALUES ('new-original')");connection.commit();connection.close()
                self.assertNotEqual(before,M.normal_rows())

    def test_terminal_replay_rechecks_live_roles_and_repairs_publication(self):
        self.run_flow(interrupt_public=True)

    def run_flow(self,*,restarted=False,cold=False,interrupt_public=False,prestart_failure=False):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);bundle=root/'bundle';bundle.mkdir();selection=root/'selection';target=root/'selected.py';target.write_bytes(b'old')
            envelope=root/'receiver.json';envelope.write_bytes(b'old-envelope');database=root/'db';database.write_bytes(b'NEVER RESTORE DB')
            row={'before_metadata':META,'after_metadata':META,'native_readable':True};rows=[(row,target,b'old',b'new')]
            def identity(unit,pid='101',inv='previous'):
                return {'MainPID':pid,'InvocationID':inv,'ActiveState':'active' if pid!='0' else 'inactive','uid':0,
                        'effective_unit':{'ExecStart':['/fixed',unit]},'effective_unit_sha256':'fixed'}
            roles={unit:identity(unit,str(100+i)) for i,unit in enumerate(M.UNITS)}
            baseline={'schema':'uif.foo-coupled-bootstrap-baseline/1','roles':deepcopy(roles),'normal_rows':{},'native':{'holds':{'exact':'seven plus two'}},'expected_sockets':[]}
            baseline_path=root/'baseline';baseline_path.write_bytes(M.wire(baseline))
            manifest={'source_commit':'1'*40,'predecessor_source_commit':'2'*40,'source_closure_sha256':'3'*64,'predecessor_source_closure_sha256':'4'*64,
                'profile':{'envelope_metadata':META,'before_sha256':M.digest(b'old-envelope')},'authority_release_sha256':'5'*64,
                'expected_effective_units':{unit:value['effective_unit'] for unit,value in roles.items()},'expected_native':baseline['native'],'expected_sockets':[]}
            calls=[];counter=[0];changed=[False];live_broken=[False];write_bad=[False]
            def read(path,**kw):
                path=Path(path)
                return path.read_bytes() if path.exists() else None
            def record(path,value):
                self.assertFalse(path.exists());path.write_bytes(M.wire(value))
            def command(argv,**kw):
                calls.append(argv)
                if argv[1]=='stop':roles[argv[2]]=identity(argv[2],'0','')
                elif argv[1]=='start':
                    self.assertEqual(target.read_bytes(),b'old' if rolling[0] else b'new')
                    counter[0]+=1;unit=argv[2];roles[unit]=identity(unit,str(200+counter[0]),'new'+str(counter[0]))
                    if cold and not rolling[0] and unit==M.CONTROL_UNIT:raise RuntimeError('boot failed')
                return SimpleNamespace()
            def live(expected,*a):
                if live_broken[0] and not rolling[0]:raise ValueError('UI is unhealthy')
                if restarted and not changed[0] and not rolling[0]:
                    changed[0]=True;roles[M.CONTROL_UNIT]=identity(M.CONTROL_UNIT,'999','stable-restarted')
                return expected['holds']
            n=SimpleNamespace(SELECTION=selection,read=read,record=record,replace=lambda p,v,meta:p.write_bytes(v),
                metadata=lambda p:META,protected_parents=lambda p:None,protected_sources=lambda *a:None,
                expected_roster_sources=lambda *a:None,live=live)
            transformer=SimpleNamespace(verify_readback=lambda *a,**kw:None)
            real_fstat=os.fstat
            def fstat(fd):
                if os.readlink('/proc/self/fd/'+str(fd)).endswith('/coupled-release/lock'):return SimpleNamespace(st_uid=0,st_mode=stat.S_IFREG|0o600,st_nlink=1)
                return real_fstat(fd)
            rolling=[False];argv=['installer','--bundle',str(bundle),'--baseline',str(baseline_path),'--manifest-sha256','a'*64,'--baseline-sha256',M.digest(baseline_path.read_bytes()),'--operation-id','b'*64,'--action','apply']
            with contextlib.ExitStack() as stack:
                for name,value in [('helper',lambda **kw:n),('load',lambda *a:(manifest,rows,[],b'profile',transformer)),('role',lambda unit:deepcopy(roles[unit])),
                    ('normal_rows',lambda:{}),('verify_retained',lambda *a:None),('sockets',lambda *a:None),('planned_parents',lambda *a:None),
                    ('make_directories',lambda *a:None),('root_profile',lambda *a:(b'new-envelope',{'structural':'safe'}))]:stack.enter_context(patch.object(M,name,side_effect=value))
                stack.enter_context(patch.object(M,'ENVELOPE',envelope));stack.enter_context(patch.object(M.os,'geteuid',return_value=0));stack.enter_context(patch.object(M.os,'fstat',side_effect=fstat))
                stack.enter_context(patch.object(M.subprocess,'run',side_effect=command));stack.enter_context(patch('sys.argv',argv))
                with contextlib.redirect_stdout(io.StringIO()):
                    if prestart_failure:
                        with patch.object(M,'verify_selected',side_effect=ValueError('prestart source differs')):
                            with self.assertRaisesRegex(ValueError,'prestart source'):M.main()
                        self.assertFalse(any(command[1]=='start' for command in calls))
                    elif cold:
                        with self.assertRaisesRegex(RuntimeError,'boot failed'):M.main()
                        for unit in M.UNITS:roles[unit]=identity(unit,'0','')
                    elif interrupt_public:
                        with patch.object(M,'publish',side_effect=OSError('publication crash')):
                            with self.assertRaises(OSError):M.main()
                        starts=len(calls);M.main();self.assertEqual(starts,len(calls))
                        roles[M.CONTROL_UNIT]['effective_unit']['ExecStart']=['/bad','active']
                        with self.assertRaises(ValueError):M.main()
                        roles[M.CONTROL_UNIT]['effective_unit']=deepcopy(manifest['expected_effective_units'][M.CONTROL_UNIT])
                    else:M.main()
                    argv[-1]='rollback';rolling[0]=True;live_broken[0]=True
                    original_index=argv.index('--operation-id')+1;argv[original_index]='c'*64
                    with self.assertRaises(ValueError):M.main()
                    argv[original_index]='b'*64;M.main()
                    self.assertEqual(target.read_bytes(),b'old');self.assertEqual(envelope.read_bytes(),b'old-envelope')
                    self.assertEqual(database.read_bytes(),b'NEVER RESTORE DB')
                    starts=len(calls);M.main();self.assertEqual(starts,len(calls))

if __name__=='__main__':unittest.main()
