#!/usr/bin/env python3
"""Bounded normal-bootstrap operations; currently the independent UIF cap prefix.

This helper never unpauses work or invokes an owner/model/claim. A future coupled
physical edition must have its own reviewed file/role plan: the Native-only
helper is not silently reused as an authority/Control installer.
"""
import argparse
from copy import deepcopy
import fcntl
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import stat
import subprocess
import time
from urllib.request import urlopen

NATIVE_HELPER_SHA256=frozenset(('6bd16cce12da5eec8711d3e0a7e2e5de7f2d2a50936da816c56caf207ef674ab','417820a994dd84931a2ea4032a621cbd1e67652de8ba504d55459b486b68a9c7'))
AUXILIARY_UNITS=('uif1348-control.service','uif-local-authority-candidate.service')


def require(value,message):
    if not value: raise ValueError(message)


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(',',':')).encode()


def digest(raw): return sha256(raw).hexdigest()


def native_helper(*,root=False):
    path=Path(__file__).with_name('apply_foo_dynamic_release.py')
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC)
    with os.fdopen(fd,'rb') as stream:
        info=os.fstat(stream.fileno());raw=stream.read(1024*1024)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink==1 and len(raw)==info.st_size
                and digest(raw) in NATIVE_HELPER_SHA256,'reviewed Native helper source differs')
        if root:
            require(info.st_uid==0 and not info.st_mode&0o022,'Native helper custody differs')
    spec=importlib.util.spec_from_file_location('_reviewed_native_install_helper',path)
    module=importlib.util.module_from_spec(spec)
    # Execute the already hash-checked buffer, not a second mutable path read.
    exec(compile(raw,str(path),'exec'),module.__dict__)
    if root: module.protected_parents(path)
    return module


def role_identity(unit):
    require(unit in AUXILIARY_UNITS,'unsupported auxiliary role')
    output=subprocess.run(['/usr/bin/systemctl','show',unit,'-p','MainPID','-p','InvocationID','-p','User','-p','ActiveState'],
                          check=True,capture_output=True,text=True,timeout=10).stdout
    result=dict(line.split('=',1) for line in output.splitlines())
    require(result['MainPID'].isdigit() and int(result['MainPID'])>0 and result['InvocationID']
            and result['ActiveState']=='active','auxiliary role is not verified active')
    require(result['User']==('983' if unit=='uif1348-control.service' else ''),'auxiliary service owner changed')
    return result


def fixed_targets(n):
    return {'workflow':n.STAGE/'workflow/workflow.yaml','launcher':n.STAGE/'launch.py','selector':n.SELECTION}


def load_bundle(n,directory,expected):
    raw=n.read(directory/'manifest.json',maximum=1024*1024)
    require(digest(raw)==expected,'normal bootstrap manifest pin differs')
    manifest=json.loads(raw)
    require(manifest['schema']=='uif.foo-normal-bootstrap/1' and manifest['mode']=='cap-only'
            and manifest['configuration_only'] is True and manifest['uif_max_concurrent']==1,
            'unsupported bootstrap mode; physical coupled installation is separate')
    require({row['name'] for row in manifest['files']}==set(fixed_targets(n)) and len(manifest['files'])==3,
            'cap prefix must contain exactly three paired files')
    rows=[]
    for row in manifest['files']:
        path=fixed_targets(n)[row['name']]
        require(row['target']==str(path),'unbounded bootstrap target')
        before=n.read(directory/'rollback'/row['name'])
        after=n.read(directory/'forward'/row['name'])
        require(digest(before)==row['before_sha256'] and digest(after)==row['after_sha256'],'bootstrap payload pin differs')
        meta=row['metadata']
        require(type(meta) is dict and set(meta)=={'uid','gid','mode','acl'} and meta['uid']==0
                and type(meta['gid']) is int and meta['gid']>=0 and type(meta['mode']) is int
                and 0<meta['mode']<=0o777 and not meta['mode']&0o022,'unsafe bootstrap target custody')
        rows.append((row,path,before,after))
    verify_cap_pair(n,rows)
    translated=[(row,path,after,before) for row,path,before,after in rows]
    n.protected_sources(translated,'apply')
    n.protected_sources(translated,'rollback')
    return manifest,rows


def verify_cap_pair(n,rows):
    members={row['name']:(before,after) for row,_,before,after in rows}
    before,after=members['workflow'];old=json.loads(before);new=json.loads(after)
    matches=[p for p in new['projects'] if p.get('name')=='UIF']
    require(len(matches)==1 and matches[0].get('max_concurrent')==1
            and type(matches[0]['max_concurrent']) is int,'UIF one-slot cap absent')
    restored=deepcopy(new);next(p for p in restored['projects'] if p.get('name')=='UIF').pop('max_concurrent')
    require(restored==old and all('max_concurrent' not in p for p in old['projects'] if p.get('name')=='UIF'),
            'cap prefix changed unrelated workflow state')
    import ast
    path=str(n.STAGE/'workflow/workflow.yaml')
    def workflow_pin(launcher):
        matches=[]
        for node in ast.walk(ast.parse(launcher)):
            if isinstance(node,ast.Compare) and len(node.comparators)==1 and isinstance(node.comparators[0],ast.Constant):
                left=ast.unparse(node.left)
                if '_CHash.sha256(_CRaw(Path(' in left and repr(path) in left: matches.append(node.comparators[0].value)
        require(len(matches)==1,'expected exact protected workflow assertion')
        return matches[0]
    old_launcher,new_launcher=members['launcher']
    require(workflow_pin(old_launcher)==digest(before) and workflow_pin(new_launcher)==digest(after),
            'workflow and launcher are not paired')
    require(new_launcher.replace(digest(after).encode(),digest(before).encode(),1)==old_launcher,
            'cap prefix changed other launcher behavior')
    old_selection,new_selection=map(json.loads,members['selector'])
    require(old_selection.get('schema')=='uif.stokowski-commissioned-normal/1' and old_selection.get('unit')==n.UNIT
            and old_selection.get('stage')==str(n.STAGE) and old_selection.get('mode')=='normal',
            'unexpected selected predecessor binding')
    require(old_selection['launcher_sha256']==digest(old_launcher)
            and new_selection['launcher_sha256']==digest(new_launcher),'selector and launcher are not paired')
    new_selection['launcher_sha256']=old_selection['launcher_sha256']
    require(new_selection==old_selection,'cap prefix changed protected selector values')
    compile(new_launcher,'<paired cap launcher>','exec')


def capture(n):
    holds=n.live()
    with urlopen('http://127.0.0.1:4213/api/v1/state',timeout=5) as response:
        state=json.loads(response.read(4*1024*1024))
    require(n.held(state)==holds,'snapshot changed during baseline capture')
    pool=state['pool'];uif=[p for p in pool['projects'] if p['name']=='UIF']
    require(len(uif)==1 and uif[0]['cap'] is None,'expected uncapped paused UIF predecessor')
    return {'schema':'uif.foo-normal-bootstrap-baseline/1','native':{'holds':holds,'unit':n.unit(),
        'workflows':n.workflows(),'startup':n.startup_witness(),'roster':n.roster_readback()},
        'pool':pool,'auxiliary':{unit:role_identity(unit) for unit in AUXILIARY_UNITS}}


def expected_native(baseline,rows,action):
    result=deepcopy(baseline['native'])
    if action=='apply':
        pool=deepcopy(baseline['pool'])
        selected=next(p for p in pool['projects'] if p['name']=='UIF')
        selected['cap']=1
        require(selected['paused'] is True and selected['running']==0,'UIF must stay paused and empty')
        selected['available']=0
        result['holds']['pool_sha256']=digest(canonical(pool))
        workflow=next(after for row,_,_,after in rows if row['name']=='workflow')
        result['workflows']['file_sha256']=digest(workflow)
    return result


def validate_state(n,baseline,rows,action):
    for unit,identity in baseline['auxiliary'].items():
        require(role_identity(unit)==identity,'cap prefix changed auxiliary role identity')
    return n.live(expected_native(baseline,rows,action))


def file_states(n,rows,*,allow_mixed=False,action='apply'):
    for row,path,before,after in rows:
        n.protected_parents(path)
        raw=n.read(path,root=True)
        allowed=(before,after) if allow_mixed else ((before,) if action=='apply' else (after,))
        require(raw in allowed and n.metadata(path)==row['metadata'],'paired file preimage or custody changed')


def selected_bytes(n,rows,action):
    for row,path,before,after in rows:
        require(n.read(path,root=True)==(after if action=='apply' else before)
                and n.metadata(path)==row['metadata'],'selected cap bytes or custody differ')


def publish_readback(n,path,readback):
    """Publish/reconcile only the exact sanitized terminal, never replay effects."""
    raw=canonical(readback)
    if path.exists():
        require(n.read(path,root=True)==raw,'public readback conflicts with original terminal')
    else:
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o444)
        with os.fdopen(fd,'wb') as stream:
            stream.write(raw);stream.flush();os.fsync(stream.fileno())
    directory=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(directory)
    finally:os.close(directory)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle',type=Path,required=True)
    parser.add_argument('--manifest-sha256',required=True)
    parser.add_argument('--baseline',type=Path,required=True)
    parser.add_argument('--baseline-sha256',required=True)
    parser.add_argument('--operation-id',required=True)
    parser.add_argument('--action',choices=('preflight','apply','rollback','status'),required=True)
    parser.add_argument('--direction',choices=('apply','rollback'),default='apply')
    args=parser.parse_args()
    require(len(args.operation_id)==64 and all(c in '0123456789abcdef' for c in args.operation_id),'exact original operation required')
    n=native_helper(root=args.action in ('apply','rollback'))
    manifest,rows=load_bundle(n,args.bundle,args.manifest_sha256)
    raw=n.read(args.baseline,maximum=1024*1024)
    require(digest(raw)==args.baseline_sha256,'bootstrap baseline pin differs')
    baseline=json.loads(raw)
    require(baseline['schema']=='uif.foo-normal-bootstrap-baseline/1','unsupported bootstrap baseline')
    journal=n.SELECTION.parent/'normal-bootstrap'
    original=journal/(args.operation_id+'.'+args.action)
    if args.action=='preflight':
        before=n.process()
        if before['MainPID']=='0':
            file_states(n,rows,allow_mixed=True)
            print(json.dumps({'status':'preflight-stopped-not-qualified','manifest_sha256':args.manifest_sha256}));return
        file_states(n,rows)
        validate_state(n,baseline,rows,'rollback')
        print(json.dumps({'status':'preflight-only','mode':'cap-only','holds':baseline['native']['holds'],
                          'auxiliary_unchanged':True,'manifest_sha256':args.manifest_sha256}));return
    if args.action=='status':
        # Only root-published, sanitized terminal readback is consumed here.
        path=journal/(args.operation_id+'.'+args.direction+'.readback.json')
        readback=json.loads(n.read(path,root=True))
        require(readback['manifest_sha256']==args.manifest_sha256
                and readback['baseline_sha256']==args.baseline_sha256,'readback original binding differs')
        action=readback['direction'];selected_bytes(n,rows,action);validate_state(n,baseline,rows,action)
        print(json.dumps(readback));return
    require(os.geteuid()==0,'protected root bootstrap installer required')
    n.protected_parents(Path(__file__));n.read(Path(__file__),root=True)
    n.protected_parents(journal);journal.mkdir(mode=0o755,exist_ok=True);n.protected_parents(journal/'lock')
    lockfd=os.open(journal/'lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
    with os.fdopen(lockfd,'r+') as lock:
        info=os.fstat(lock.fileno());require(info.st_uid==0 and stat.S_ISREG(info.st_mode) and info.st_nlink==1
            and not info.st_mode&0o077,'bootstrap lock custody differs')
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        intent=journal/(args.operation_id+'.'+args.action+'.intent.json')
        terminal=journal/(args.operation_id+'.'+args.action+'.terminal.json')
        stopped=journal/(args.operation_id+'.'+args.action+'.stopped.json')
        started=journal/(args.operation_id+'.'+args.action+'.started.json')
        before=n.process()
        if terminal.exists():
            prior=json.loads(n.read(terminal,root=True))
            require(prior['manifest_sha256']==args.manifest_sha256 and prior['baseline_sha256']==args.baseline_sha256,
                    'original terminal binding differs')
            selected_bytes(n,rows,args.action);validate_state(n,baseline,rows,args.action)
            publish_readback(n,journal/(args.operation_id+'.'+args.action+'.readback.json'),prior)
            print(json.dumps(prior));return
        if intent.exists():
            prior=json.loads(n.read(intent,root=True))
            require(prior['manifest_sha256']==args.manifest_sha256 and prior['baseline_sha256']==args.baseline_sha256,
                    'original bootstrap input binding differs')
            require(before['MainPID']=='0' and stopped.exists(),'original bootstrap stop/start is uncertain')
        elif args.action=='rollback':
            prefix=journal/(args.operation_id+'.apply')
            apply_intent=prefix.with_suffix('.apply.intent.json')
            apply_stop=prefix.with_suffix('.apply.stopped.json')
            require(apply_intent.exists() and apply_stop.exists(),'rollback requires same original acknowledged apply')
            prior=json.loads(n.read(apply_intent,root=True))
            require(prior['manifest_sha256']==args.manifest_sha256 and prior['baseline_sha256']==args.baseline_sha256,
                    'rollback original binding differs')
            if before['MainPID']!='0':
                apply_started=prefix.with_suffix('.apply.started.json')
                require(apply_started.exists() and json.loads(n.read(apply_started,root=True))['process']==before,
                        'live rollback is not bound to this original successor')
                selected_bytes(n,rows,'apply')
            for unit,identity in baseline['auxiliary'].items():require(role_identity(unit)==identity,'auxiliary role changed')
            file_states(n,rows,allow_mixed=True)
            n.record(intent,{'manifest_sha256':args.manifest_sha256,'baseline_sha256':args.baseline_sha256,'predecessor':before})
        else:
            file_states(n,rows);validate_state(n,baseline,rows,'rollback')
            n.record(intent,{'manifest_sha256':args.manifest_sha256,'baseline_sha256':args.baseline_sha256,'predecessor':before})
        try:
            if n.process()['MainPID']!='0':subprocess.run(['/usr/bin/systemctl','stop',n.UNIT],check=True,timeout=120)
            require(n.process()['MainPID']=='0','Native stop outcome uncertain')
            if not stopped.exists():n.record(stopped,{'process':n.process()})
            file_states(n,rows,allow_mixed=True)
            for row,path,old,new in rows:n.replace(path,new if args.action=='apply' else old,row['metadata'])
            subprocess.run(['/usr/bin/systemctl','start',n.UNIT],check=True,timeout=120)
            if not started.exists():n.record(started,{'process':n.process()})
            deadline=time.monotonic()+45
            while True:
                try:
                    selected_bytes(n,rows,args.action);holds=validate_state(n,baseline,rows,args.action)
                    require(n.process()['MainPID']!='0' and n.process()['InvocationID']!=before['InvocationID'],'replacement not verified')
                    break
                except Exception:
                    if time.monotonic()>=deadline:raise
                    time.sleep(1)
            readback={'schema':'uif.foo-normal-install-readback/1','operation_id':args.operation_id,
                      'manifest_sha256':args.manifest_sha256,'baseline_sha256':args.baseline_sha256,
                      'mode':'cap-only','configuration_only':True,'runtime_source_commit':None,
                      'direction':args.action,'status':'installed-paused-cap' if args.action=='apply' else 'rolled-back-paused-cap',
                      'native':n.process(),'holds':holds,'uif_cap':1 if args.action=='apply' else None,
                      'auxiliary_unchanged':True,'selected_files':{row['name']:row['after_sha256' if args.action=='apply' else 'before_sha256'] for row,_,_,_ in rows}}
            n.record(terminal,readback)
            # A distinct readback per direction preserves both original terminals.
            public=journal/(args.operation_id+'.'+args.action+'.readback.json')
            publish_readback(n,public,readback)
            print(json.dumps(readback))
        except BaseException as exc:
            print(json.dumps({'status':'outcome-uncertain','operation_id':args.operation_id,'error_type':type(exc).__name__}))
            raise


if __name__=='__main__':main()
