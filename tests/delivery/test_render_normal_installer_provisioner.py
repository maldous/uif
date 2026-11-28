"""Fixed maintenance provisioning in disposable custody; no installer invocation."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

DELIVERY = Path(__file__).parents[2]/'tools/delivery'
sys.path.insert(0,str(DELIVERY))
import commissioned_normal_service as normal
import commit_commissioned_normal_selection as transaction
import guarded_service_upgrade as guard
from render_detached_normal_stage import render_detached_normal_stage
from render_normal_install_receiver import SOURCE_MODULES
from render_normal_installer_provisioner import render_normal_installer_provisioner, DESTINATION, RECEIVER
from stage_commissioned_normal_runtime import REQUIRED

DRIVER = r'''
from contextlib import contextmanager
from hashlib import sha256
import json, os
from pathlib import Path
import runpy, shutil, sys

script,case = sys.argv[1:]
root=Path(script).parent
main=runpy.run_path(script)['main'];scope=main.__globals__
assert scope['DESTINATION']=='/var/lib/uif-stokowski/idle-upgrade/normal-install-v1'
assert scope['ROOT_UID']==0
assert sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode
scope['DESTINATION']=str(root/'protected/normal-install-v1')
scope['ROOT_UID']=os.getuid()
opened=[]
@contextmanager
def directory(path,*,protected):
    path=Path(path)
    assert path in (root/'protected',root/'incoming')
    opened.append(str(path))
    info=path.lstat()
    assert info.st_uid==os.getuid() and not info.st_mode&0o022 and not path.is_symlink()
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:yield fd
    finally:os.close(fd)
scope['directory']=directory
original_load=scope['load_sources']
def load(values):
    modules=original_load(values)
    def never(*args,**kwargs):raise AssertionError('installer/selection effect was invoked')
    modules['install_commissioned_normal_selection']._stage_and_select_from_trusted_owner=never
    modules['commit_commissioned_normal_selection'].commit_normal_selection=never
    return modules
scope['load_sources']=load
sys.argv=[script]+(['injected'] if case=='args' else [])
target=Path(scope['DESTINATION']);parent=target.parent
if case=='root':scope['ROOT_UID']=-1
if case in ('args','root','bad-source','bad-original','bad-package','linked-input','same-original'):
    try:main()
    except (OSError,ValueError,RuntimeError):
        assert not target.exists()
        assert not (parent/scope['INTENT']).exists()
    else:raise AssertionError('invalid provisioning admitted')
elif case=='interrupted':
    original=scope['publish_record']
    def lose_receipt(fd,parent,name,raw):
        if name==scope['RECEIPT']:raise OSError('crash after complete directory publication')
        return original(fd,parent,name,raw)
    scope['publish_record']=lose_receipt
    try:main()
    except OSError:pass
    else:raise AssertionError('expected lost receipt')
    before={p.name:p.read_bytes() for p in target.iterdir()}
    scope['publish_record']=original
    shutil.rmtree(root/'incoming')
    result=main()
    assert before=={p.name:p.read_bytes() for p in target.iterdir()}
    assert result['status']=='provisioned_not_selected'
else:
    result=main()
    assert result['status']=='provisioned_not_selected'
    assert set(p.name for p in target.iterdir())==set(scope['EXPECTED'])
    before={p.name:(p.stat().st_ino,p.stat().st_mtime_ns,p.read_bytes()) for p in target.iterdir()}
    assert all(sha256(p.read_bytes()).hexdigest()==scope['EXPECTED'][p.name] for p in target.iterdir())
    if case=='different-original':
        scope['PROVISIONING_ORIGINAL']='e'*64
        try:main()
        except RuntimeError:pass
        else:raise AssertionError('conflicting operation admitted')
    elif case=='changed-target':
        (target/'selection.json').chmod(0o600);(target/'selection.json').write_bytes(b'changed')
        try:main()
        except PermissionError:pass
        else:raise AssertionError('changed target admitted')
    else:
        shutil.rmtree(root/'incoming')
        assert main()==result
        assert before=={p.name:(p.stat().st_ino,p.stat().st_mtime_ns,p.read_bytes()) for p in target.iterdir()}
print(json.dumps({'case':case,'result':'passed','target_exists':target.exists()}))
'''


class RenderNormalInstallerProvisioner(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory()))
        self.incoming=self.root/'incoming';self.incoming.mkdir(mode=0o700)
        (self.root/'protected').mkdir(mode=0o700)
        self.sources={name:(DELIVERY/(name+'.py')).read_bytes() for name in SOURCE_MODULES}
        members={name:(b'synthetic retained member; never executed',0o555 if name=='venv/bin/python3.12' else 0o444) for name in REQUIRED}
        archive,pins=render_detached_normal_stage(members)
        stage='/opt/uif-stokowski/uif1313-normal-0123456-candidate'
        selector=normal.render_normal_selection(stage,source_head='a'*40,source_tree='b'*40,
            release_sha256=pins['members_sha256'],launcher_sha256=sha256(members['launch.py'][0]).hexdigest(),
            interpreter_sha256=sha256(members['venv/bin/python3.12'][0]).hexdigest(),authority_config_sha256='c'*64)
        dropin=normal.render_normal_dropin(stage)
        self.artifacts={'bundle.tar':archive,'selection.json':selector,'90-uif-commissioned-normal.conf':dropin}
        pin=lambda raw:sha256(raw).hexdigest()
        approval=transaction.NormalRuntimeStageApproval('b'*64,Path(stage).name,pin(archive),pins['members_sha256'],
            pin(guard.selector_dropin()),'e'*64)
        original=transaction.SelectionOriginal('a'*64,approval,None,None,approval.prior_dropin_sha256,
            pin(selector),pin(dropin),transaction.effective.NormalEffectiveOriginal(stage,pin(dropin),pin(dropin),0,0,(),()))
        self.raw=transaction.encode_selection_original(original)
        self.script=self.root/'provision.py'
        self.write_inputs()

    def write_inputs(self,*,original=None,artifacts=None,operation='f'*64):
        original=self.raw if original is None else original
        artifacts=self.artifacts if artifacts is None else artifacts
        files={name+'.py':raw for name,raw in self.sources.items()}
        files.update(artifacts);files['selection-original.json']=original
        for name,raw in files.items():
            p=self.incoming/name
            if p.exists():p.chmod(0o600)
            p.write_bytes(raw);p.chmod(0o400)
        rendered=render_normal_installer_provisioner(input_directory=str(self.incoming),
            provisioning_original_id=operation,sources=self.sources,selection_original_sha256=sha256(original).hexdigest(),
            artifact_sha256={name:sha256(raw).hexdigest() for name,raw in artifacts.items()})
        self.script.write_bytes(rendered)
        return rendered

    def run_case(self,case):
        result=subprocess.run([sys.executable,'-I','-S','-B','-c',DRIVER,str(self.script),case],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        return json.loads(result.stdout)

    def test_exact_closure_and_same_original_readback_without_input_replay(self):self.run_case('valid')
    def test_recover_after_directory_publish_before_receipt(self):self.run_case('interrupted')
    def test_different_provisioning_original_refuses_existing_target(self):self.run_case('different-original')
    def test_changed_existing_member_is_never_overwritten(self):self.run_case('changed-target')
    def test_argument_and_root_identity_are_fixed(self):
        self.run_case('args');self.run_case('root')
    def test_changed_source_refuses_before_any_protected_intent(self):
        p=self.incoming/(SOURCE_MODULES[0]+'.py');p.chmod(0o600);p.write_bytes(b'raise AssertionError("untrusted code")')
        self.run_case('bad-source')
    def test_noncanonical_original_refuses_even_with_matching_input_pin(self):
        self.write_inputs(original=json.dumps(json.loads(self.raw),indent=2).encode())
        self.run_case('bad-original')
    def test_original_cannot_be_reused_as_provisioning_operation(self):
        self.write_inputs(operation='a'*64);self.run_case('same-original')
    def test_canonical_original_cannot_authorize_different_artifacts(self):
        self.write_inputs(artifacts={**self.artifacts,'selection.json':b'changed selector'})
        self.run_case('bad-package')
    def test_input_symlink_refuses(self):
        p=self.incoming/'selection-original.json';p.unlink();p.symlink_to(self.script)
        self.run_case('linked-input')
    def test_isolation_required_before_root_or_path_access(self):
        result=subprocess.run([sys.executable,str(self.script)],capture_output=True,text=True)
        self.assertNotEqual(result.returncode,0);self.assertIn('isolated provisioning flags',result.stderr)
        self.assertFalse((self.root/'protected/normal-install-v1').exists())
    def test_renderer_refuses_paths_or_unbound_pin_sets(self):
        arguments=dict(input_directory=str(self.incoming),provisioning_original_id='f'*64,sources=self.sources,
            selection_original_sha256=sha256(self.raw).hexdigest(),artifact_sha256={name:sha256(raw).hexdigest() for name,raw in self.artifacts.items()})
        for change in ({'input_directory':DESTINATION},{'input_directory':'relative/path'},
                       {'input_directory':'/tmp/../escape'},{'artifact_sha256':{}},{'provisioning_original_id':'not-a-pin'}):
            with self.subTest(change=change),self.assertRaises(ValueError):render_normal_installer_provisioner(**(arguments|change))

    def test_reviewed_inputs_render_deterministically_without_creating_an_original(self):
        before={p.name:p.read_bytes() for p in self.incoming.iterdir()}
        first=self.script.read_bytes()
        second=render_normal_installer_provisioner(input_directory=str(self.incoming),
            provisioning_original_id='f'*64,sources=self.sources,selection_original_sha256=sha256(self.raw).hexdigest(),
            artifact_sha256={name:sha256(raw).hexdigest() for name,raw in self.artifacts.items()})
        self.assertEqual(first,second)
        self.assertEqual(before,{p.name:p.read_bytes() for p in self.incoming.iterdir()})
        self.assertFalse(tuple((self.root/'protected').iterdir()))
