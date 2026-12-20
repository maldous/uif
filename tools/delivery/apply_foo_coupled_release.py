#!/usr/bin/env python3
"""Fixed Foo authority/Control/Native bootstrap transaction, never a command runner.

Only the release owner invokes this protected installer. It leaves all projects
paused and does not admit a canary. Existing originals and SQLite are retained.
"""
import argparse
import fcntl
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import re
import socket
import sqlite3
import stat
import struct
import subprocess
import time
from urllib.request import urlopen

NATIVE_HELPER_SHA='417820a994dd84931a2ea4032a621cbd1e67652de8ba504d55459b486b68a9c7'
PROFILE_HELPER_SHA='e3f91f31b383278be0cb122866eb17fe740dfe129f001bab5a5b059fbcabc96c'
AUTHORITY=Path('/opt/uif-local-authority-candidate')
ENVELOPE=Path('/var/lib/uif-local-authority-candidate/receiver.json')
DATABASE=ENVELOPE.with_name('authority.sqlite')
AUTH_UNIT='uif-local-authority-candidate.service'
CONTROL_UNIT='uif1348-control.service'
NATIVE_UNIT='stokowski-foo.service'
REVIEW_UNIT='uif1359-ordinary-openrouter-review.service'
UNITS=(AUTH_UNIT,CONTROL_UNIT,NATIVE_UNIT,REVIEW_UNIT)
STOP_ORDER=(NATIVE_UNIT,CONTROL_UNIT,REVIEW_UNIT,AUTH_UNIT)
START_ORDER=(AUTH_UNIT,REVIEW_UNIT,CONTROL_UNIT,NATIVE_UNIT)
AUTHORITY_FILES=frozenset(('authority.mjs','normal-delivery.mjs','receiver.py','foo_normal_delivery_pins.py',
 'engine-bridge.mjs','protocol.mjs','source-overlay.mjs','chat-tool-envelope.mjs','fresh-assessment-report.mjs',
 'openrouter-metadata.mjs','local-linear-binding.mjs'))
NORMAL_TABLES=('normal_deliveries','normal_delivery_receipts')
RETAINED_ROOT=Path('/var/lib/uif-stokowski/native-core-workspaces/uif')
CORE_LEDGER=Path('/opt/uif-stokowski/native-core-20261113-a1/.stokowski/ledger.jsonl')


def require(ok,why):
    if not ok:raise ValueError(why)


def wire(value):return json.dumps(value,sort_keys=True,separators=(',',':')).encode()
def digest(value):return sha256(value).hexdigest()


def source_module(path,expected,*,protected=False):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC)
    with os.fdopen(fd,'rb') as stream:
        info=os.fstat(stream.fileno());raw=stream.read(1024*1024)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink==1 and len(raw)==info.st_size
                and digest(raw)==expected,'reviewed installer dependency differs')
        require(not protected or info.st_uid==0 and not info.st_mode&0o022,'installer dependency custody differs')
    scope={'__name__':'_reviewed_bootstrap_dependency','__file__':str(path)}
    exec(compile(raw,str(path),'exec'),scope)
    return type('SourceModule',(),scope)


def helper(*,protected=False):
    path=Path(__file__).with_name('apply_foo_dynamic_release.py')
    n=source_module(path,NATIVE_HELPER_SHA,protected=protected)
    if protected:n.protected_parents(path)
    return n


def extra_target(name):
    parts=Path(name).parts
    require(not Path(name).is_absolute() and '..' not in parts,'unsafe coupled member')
    if len(parts)==2 and parts[0]=='authority' and parts[1] in AUTHORITY_FILES:
        return AUTHORITY/parts[1]
    if len(parts)==2 and parts[0]=='maintenance' and re.fullmatch(r'(?:ordinary_assess_lineage|ordinary_author_runtime_site)[a-z0-9_.-]*[.]py',parts[1]):
        return Path('/opt/uif-stokowski/uif1359-local-maintenance-7d054c2')/parts[1]
    if parts[0]=='canary-owner' and len(parts)>1 and all(re.fullmatch(r'[A-Za-z0-9_.-]+',part) for part in parts[1:]) and Path(name).suffix in ('.py','.json'):
        return Path('/etc/uif/ordinary-uif1348/canary-20261210/owner').joinpath(*parts[1:])
    if parts[0]=='canary-policy' and len(parts)>1 and all(re.fullmatch(r'[A-Za-z0-9_.-]+',part) for part in parts[1:]) and Path(name).suffix in ('.py','.json'):
        return Path('/etc/uif/ordinary-uif1348/canary-20261210').joinpath(*parts[1:])
    if parts[0]=='control-python' and len(parts)>=4 and re.fullmatch('[0-9a-f]{64}',parts[1]) and parts[2]=='uif' and all(re.fullmatch('[A-Za-z0-9_]+',part) for part in parts[3:-1]) and re.fullmatch('[A-Za-z0-9_]+[.]py',parts[-1]):
        return Path('/etc/uif/ordinary-uif1348/canary-20261210').joinpath(*parts)
    if len(parts)==2 and parts[0]=='versioned-owner' and re.fullmatch(r'[A-Za-z0-9_.-]+[.][0-9a-f]{8}[.]py',parts[1]):
        return Path('/opt/uif-stokowski/uif1382-canary-20261210')/parts[1]
    fixed={
      'control/role':'/etc/uif/ordinary-uif1348/control-role.normal-v10.json',
      'native/role':'/etc/uif/ordinary-uif1348/native-role.normal-v10.json',
      'control/site':'/etc/uif/ordinary-uif1348/control-site.normal-v10.py',
      'control/entry':'/etc/uif/ordinary-uif1348/control-entry.normal-v10.py',
      'native/site':'/etc/uif/ordinary-uif1348/native-site.normal-v10.py',
      'config/review':'/etc/uif-stokowski/ordinary-openrouter-review.json',
      'config/publisher-git':'/etc/uif-stokowski/canary-20261210-publisher.gitconfig',
      'config/publisher-enrollment':'/etc/uif-stokowski/canary-20261210-publisher.json',
      'unit/control-normal':'/etc/systemd/system/uif1348-control.service.d/50-normal-delivery.conf',
      'unit/reviewer':'/etc/systemd/system/uif1359-ordinary-openrouter-review.service'}
    require(name in fixed,'unsupported fixed coupled member')
    return Path(fixed[name])


def validate_meta(meta):
    require(type(meta) is dict and set(meta)=={'uid','gid','mode','acl'} and meta['uid']==0
      and type(meta['gid']) is int and meta['gid']>=0 and type(meta['mode']) is int
      and 0<meta['mode']<=0o777 and not meta['mode']&0o022,'unsafe protected file metadata')


def load(n,directory,pin):
    raw=n.read(directory/'coupled-manifest.json',maximum=2*1024*1024)
    require(digest(raw)==pin,'coupled manifest pin differs')
    m=json.loads(raw)
    require(m['schema']=='uif.foo-coupled-bootstrap/1' and m['mode']=='coupled-normal'
      and m['leave_paused'] is True and re.fullmatch('[0-9a-f]{40}',m['source_commit']), 'unsupported coupled release')
    descriptor=m['native'];native_dir=directory/descriptor['directory']
    native_rows=n.bundle(native_dir,descriptor['manifest_sha256'])
    rows=[(row,path,old,new) for row,path,new,old in native_rows]
    seen={str(path) for _,path,_,_ in rows}
    for row in m['files']:
        path=extra_target(row['name']);require(str(path)==row['target'] and str(path) not in seen,'duplicate or unrelated coupled target')
        seen.add(str(path));after=n.read(directory/'forward'/row['name'])
        require(digest(after)==row['after_sha256'],'coupled successor payload differs')
        before=None
        if row['before_sha256'] is not None:
            before=n.read(directory/'rollback'/row['name']);require(digest(before)==row['before_sha256'],'coupled predecessor payload differs')
            validate_meta(row['before_metadata'])
        validate_meta(row['after_metadata']);rows.append((row,path,before,after))
    require(AUTHORITY_FILES<=set(row['name'].removeprefix('authority/') for row in m['files'] if row['name'].startswith('authority/')),
            'incomplete physical authority closure')
    selected={row['name'].removeprefix('authority/'):digest(new) for row,path,old,new in rows if row.get('name','').startswith('authority/')}
    require(digest(wire(selected))==m['authority_release_sha256'],'authority closure differs')
    profile=n.read(directory/'authority-profile/profile.json');require(digest(profile)==m['profile']['profile_sha256'],'profile packet differs')
    transformer=source_module(directory/'authority-profile/profile_transform.py',PROFILE_HELPER_SHA)
    require(m['profile']['helper_sha256']==PROFILE_HELPER_SHA,'unreviewed profile transformer')
    planned=m.get('directories',[])
    require(type(planned) is list and len(planned)==len(set(planned)),'duplicate coupled directory')
    parents={str(parent) for _,path,_,_ in rows for parent in path.parents}
    require(all(path in parents and path.startswith(('/etc/uif/','/opt/uif-stokowski/','/opt/uif-local-authority-candidate/')) for path in planned),
            'unrelated coupled directory')
    require(set(m['expected_effective_units'])==set(UNITS),'exact role command projections required')
    validate_unit_payloads(n,rows)
    return m,rows,native_rows,profile,transformer


def role(unit):
    require(unit in UNITS,'unrelated service')
    fields=('ExecStart','User','Group','WorkingDirectory','DropInPaths','FragmentPath','UMask','Restart')
    output=subprocess.run(['/usr/bin/systemctl','show',unit,*[x for field in fields+('MainPID','InvocationID','ActiveState') for x in ('-p',field)]],check=True,capture_output=True,text=True,timeout=10).stdout
    values=dict(line.split('=',1) for line in output.splitlines())
    identity={key:values.pop(key) for key in ('MainPID','InvocationID','ActiveState')}
    match=re.search(r'path=(.*?)\s*;\s*argv\[\]=(.*?)\s*;\s*ignore_errors=',values['ExecStart'])
    require(match is not None,'service command unavailable');values['ExecStart']=[match[1].strip(),match[2].strip()]
    uid={'':0,'root':0,'user':1000,'983':983,'uif-review':883}.get(values['User'])
    require(uid=={AUTH_UNIT:0,CONTROL_UNIT:983,NATIVE_UNIT:1000,REVIEW_UNIT:883}[unit],'coupled service owner changed')
    return {**identity,'uid':uid,'effective_unit':values,'effective_unit_sha256':digest(wire(values)),'effective_unit_projection':'systemd-untruncated-argv/2'}


def normal_rows():
    # Read only these protocol metadata tables. Never copy, restore, reset or
    # delete the live database, histories, claims or original receipts.
    connection=sqlite3.connect('file:'+str(DATABASE)+'?mode=ro',uri=True,timeout=5)
    try:
        connection.execute('BEGIN');summary={}
        existing={row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table in NORMAL_TABLES:
            rows=[] if table not in existing else connection.execute('SELECT * FROM '+table+' LIMIT 10001').fetchall()
            require(len(rows)<=10000,'normal metadata exceeds bootstrap bound')
            normalized=sorted(wire([{'bytes':v.hex()} if isinstance(v,bytes) else v for v in row]).decode() for row in rows)
            summary[table]={'count':len(rows),'sha256':digest(wire(normalized))}
        return summary
    finally:connection.close()


def planned_parents(n,path,planned=()):
    for parent in reversed(path.parents):
        if not parent.exists():
            require(str(parent) in planned,'undeclared new protected parent');continue
        info=parent.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid==0 and not info.st_mode&0o022,'unprotected coupled target parent')


def make_directories(n,paths):
    for text in sorted(paths,key=lambda value:len(Path(value).parts)):
        path=Path(text);planned_parents(n,path)
        if path.exists():
            info=path.lstat();require(stat.S_ISDIR(info.st_mode) and info.st_uid==0 and not info.st_mode&0o022,'protected directory changed')
        else:path.mkdir(mode=0o755)


def check_files(n,rows,*,planned=(),direction='apply',mixed=False):
    for row,path,old,new in rows:
        planned_parents(n,path,planned);raw=n.read(path,root=True,absent=True)
        expected=(old,new) if mixed else ((old,) if direction=='apply' else (new,))
        require(raw in expected,'coupled target preimage is unknown')
        if raw is not None:
            meta=row['before_metadata'] if raw==old else row['after_metadata']
            require(n.metadata(path)==meta,'coupled file custody changed')


def verify_selected(n,rows,direction):
    for row,path,old,new in rows:
        raw=new if direction=='apply' else old
        actual=n.read(path,root=True,absent=True)
        require(actual==raw,'coupled selected bytes differ')
        if raw is not None:require(n.metadata(path)==row['after_metadata' if direction=='apply' else 'before_metadata'],'coupled selected metadata differs')



def retained_specification():
    with urlopen('http://127.0.0.1:4213/api/v1/state',timeout=5) as response:
        value=json.loads(response.read(4*1024*1024))
    entries=value['running']+value['retrying'];cases=[]
    for row in entries:
        require(row['project_name']=='UIF' and re.fullmatch('UIF-[1-9][0-9]*',row['issue_identifier'])
                and re.fullmatch('[0-9a-f-]{36}',row['issue_id']),'unexpected retained scope')
        cases.append({'issue_id':row['issue_id'],'identifier':row['issue_identifier']})
    require(len(cases)==len({r['issue_id'] for r in cases}),'duplicate retained original')
    return cases


def retained_files(n,cases):
    roots=RETAINED_ROOT;records={}
    for case in cases:
        require(re.fullmatch('UIF-[1-9][0-9]*',case['identifier']),'invalid retained workspace label')
        workspace=roots/case['identifier'];files=[]
        if workspace.exists():
            require(workspace.resolve(strict=True)==workspace,'retained workspace path changed')
            for relative in ('.stokowski/settlement.json',):
                path=workspace/relative
                if path.exists():files.append(path)
            for relative in ('.stokowski/artifacts','.git/uif-original-effects'):
                directory=workspace/relative
                if directory.exists():
                    require(directory.resolve(strict=True)==directory and directory.is_dir(),'retained original directory changed')
                    found=list(directory.rglob('*'));require(len(found)<=512,'retained original bound exceeded')
                    for path in found:
                        require(not path.is_symlink(),'retained original symlink refused')
                        if path.is_file():files.append(path)
        members={}
        for path in sorted(files):
            raw=n.read(path,maximum=4*1024*1024)
            if path.name=='settlement.json':raw=wire(json.loads(raw))
            members[str(path.relative_to(workspace))]=digest(raw)
        records[case['issue_id']]={'members':members,'sha256':digest(wire(members))}
    ledger=CORE_LEDGER
    raw=n.read(ledger,maximum=32*1024*1024);rows=[];ids={case['issue_id'] for case in cases}
    for line in raw.splitlines():
        if not line:continue
        record=json.loads(line)
        if record.get('issue_id') in ids:rows.append(record)
    checkpoint=n.read(n.STAGE/'retained-startup.json',root=True)
    return {'workspaces':records,'ledger_count':len(rows),'ledger_sha256':digest(wire(rows)),
            'retry_checkpoint_sha256':digest(checkpoint)}


def retained_authority(cases,columns=None):
    ids={case['issue_id'] for case in cases};connection=sqlite3.connect('file:'+str(DATABASE)+'?mode=ro',uri=True,timeout=5)
    try:
        connection.execute('BEGIN');result={}
        tables=[row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        for table in tables:
            quoted='"'+table.replace('"','""')+'"'
            available=[row[1] for row in connection.execute('PRAGMA table_info('+quoted+')')]
            chosen=available if columns is None else columns.get(table,available)
            if not chosen:continue
            require(set(chosen)<=set(available),'retained authority column removed')
            select=','.join('"'+name.replace('"','""')+'"' for name in chosen)
            values=connection.execute('SELECT '+select+' FROM '+quoted+' LIMIT 10001').fetchall()
            require(len(values)<=10000,'retained authority metadata exceeds bound')
            matched=[]
            for row in values:
                text=' '.join(value.decode('utf-8','replace') if isinstance(value,bytes) else str(value) for value in row)
                if any(identity in text for identity in ids):
                    matched.append(digest(wire([{'blob_sha256':digest(value)} if isinstance(value,bytes) else value for value in row])))
            if matched or columns is not None and table in columns:
                result[table]={'columns':chosen,'count':len(matched),'sha256':digest(wire(sorted(matched)))}
        return result
    finally:connection.close()


def retained_snapshot(n,cases,reference=None):
    return {'files':retained_files(n,cases),'authority':retained_authority(cases,
            None if reference is None else {table:row['columns'] for table,row in reference['authority'].items()})}


def verify_retained(n,baseline):
    require(retained_snapshot(n,baseline['retained_cases'],baseline['retained'])==baseline['retained'],
            'retained settlement, retry, ledger or authority original changed')


def verify_roles(m,observed,direction,baseline):
    expected=baseline['roles'] if direction=='rollback' else m['expected_effective_units']
    for unit,value in observed.items():
        require(int(value['MainPID'])>0 and value['ActiveState']=='active','coupled role is not active')
        projection=expected[unit]['effective_unit'] if direction=='rollback' else expected[unit]
        require(value['effective_unit']==projection,'selected effective role command/config differs')


def root_profile(n,m,directory,transformer,profile,operation):
    raw=n.read(ENVELOPE,root=True,maximum=2*1024*1024)
    require(n.metadata(ENVELOPE)==m['profile']['envelope_metadata'],'receiver envelope custody differs')
    require(digest(raw)==m['profile']['before_sha256'],'receiver envelope preimage differs')
    return transformer.transform_envelope(raw,profile,expected_before_sha256=m['profile']['before_sha256'],
      expected_profile_sha256=m['profile']['profile_sha256'],source_root=directory/'forward/authority',
      expected_code_sha256=m['authority_release_sha256'],original_id=operation,prior_outcome='not-started')


def sockets(m,roles):
    for entry in m['expected_sockets']:
        path=Path(entry['path'])
        require(str(path).startswith(('/run/uif-1348-7cf1f8ae/','/run/uif-local-authority-candidate/'))
                and '..' not in path.parts and entry['unit'] in UNITS,'unrelated role socket')
        require(stat.S_ISSOCK(path.lstat().st_mode),'expected role socket absent')
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as client:
            client.settimeout(3);client.connect(str(path))
            pid,uid,gid=struct.unpack('3i',client.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
            require(uid==entry['uid']==roles[entry['unit']]['uid'] and str(pid)==roles[entry['unit']]['MainPID'],
                    'role socket is not owned by selected current service')



def postcondition(n,m,rows,native_rows,baseline,direction):
    observed={unit:role(unit) for unit in UNITS};verify_roles(m,observed,direction,baseline)
    verify_selected(n,rows,direction)
    sockets({'expected_sockets':baseline['expected_sockets'] if direction=='rollback' else m['expected_sockets']},observed)
    expected=baseline['native'] if direction=='rollback' else m['expected_native']
    holds=n.live(expected,n.expected_roster_sources(native_rows,direction,expected))
    require(normal_rows()==baseline['normal_rows'],'bootstrap admitted new normal originals')
    verify_retained(n,baseline)
    return observed,holds


def validate_unit_payloads(n,rows):
    by_name={row.get('name'): (old,new) for row,path,old,new in rows}
    if 'unit/control-normal' in by_name:
        required={'control/role','control/site','control/entry'}
        require(required<=set(by_name),'Control role/site/entry selection incomplete')
        role_pin=digest(by_name['control/role'][1]);site_pin=digest(by_name['control/site'][1])
        expected=('[Service]\nExecStart=\nExecStart='+str(n.STAGE/'venv/bin/python3.12')+' -I -S -B '
          +str(extra_target('control/entry'))+' control --manifest '+str(extra_target('control/role'))
          +' --manifest-sha256 '+role_pin+' --site '+str(extra_target('control/site'))
          +' --site-sha256 '+site_pin+' --recovery-interval 30\n').encode()
        require(by_name['unit/control-normal'][1]==expected,'Control drop-in changes unsupported command/privilege')
    if 'unit/reviewer' in by_name:
        old,new=by_name['unit/reviewer'];require(old is not None and 'config/review' in by_name,'Review unit predecessor/config missing')
        old_pin=digest(wire(json.loads(by_name['config/review'][0])));new_pin=digest(wire(json.loads(by_name['config/review'][1])))
        before=('Environment=UIF_ORDINARY_OPENROUTER_REVIEW_SHA256='+old_pin).encode()
        after=('Environment=UIF_ORDINARY_OPENROUTER_REVIEW_SHA256='+new_pin).encode()
        require(old.count(before)==1 and old.replace(before,after,1)==new,'Review unit changes unsupported service properties')


def stopped():
    return all(role(unit)['MainPID']=='0' for unit in UNITS)


def write_files(n,rows,direction):
    for row,path,old,new in rows:
        value=new if direction=='apply' else old
        meta=row['after_metadata' if direction=='apply' else 'before_metadata']
        if value is not None and n.read(path,root=True,absent=True)==value and n.metadata(path)==meta:
            continue  # Independently verified immutable prerequisite; preserve inode/mtime.
        if value is not None:n.replace(path,value,row['after_metadata' if direction=='apply' else 'before_metadata'])
        elif path.exists():
            require(n.read(path,root=True)==new and n.metadata(path)==row['after_metadata'],'rollback new file changed')
            path.unlink();fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
            try:os.fsync(fd)
            finally:os.close(fd)


def publish(n,path,value):
    raw=wire(value)
    if path.exists():require(n.read(path,root=True)==raw,'coupled public readback conflict')
    else:
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o444)
        with os.fdopen(fd,'wb') as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
    fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('bundle','baseline'):parser.add_argument('--'+name,type=Path,required=True)
    for name in ('manifest-sha256','baseline-sha256','operation-id'):parser.add_argument('--'+name,required=True)
    parser.add_argument('--action',choices=('preflight','apply','rollback'),required=True)
    args=parser.parse_args();require(re.fullmatch('[0-9a-f]{64}',args.operation_id),'exact coupled original required')
    n=helper(protected=args.action!='preflight');m,rows,native_rows,profile,transformer=load(n,args.bundle,args.manifest_sha256)
    baseline_raw=n.read(args.baseline,maximum=1024*1024);require(digest(baseline_raw)==args.baseline_sha256,'coupled baseline pin differs')
    baseline=json.loads(baseline_raw);require(baseline['schema']=='uif.foo-coupled-bootstrap-baseline/1','unsupported coupled baseline')
    if args.action=='preflight':
        n.live(baseline['native']);check_files(n,rows,planned=m.get('directories',()))
        require({unit:role(unit) for unit in UNITS}==baseline['roles'],'coupled predecessor services changed')
        sockets({'expected_sockets':baseline['expected_sockets']},baseline['roles'])
        require(normal_rows()==baseline['normal_rows'],'normal originals changed')
        verify_retained(n,baseline)
        _,receipt=root_profile(n,m,args.bundle,transformer,profile,args.operation_id)
        print(json.dumps({'status':'coupled-preflight-only','profile':receipt,'native_holds':baseline['native']['holds']}));return
    require(os.geteuid()==0,'coupled root installer required');n.protected_parents(Path(__file__));n.read(Path(__file__),root=True)
    journal=n.SELECTION.parent/'coupled-release';n.protected_parents(journal);journal.mkdir(mode=0o755,exist_ok=True);n.protected_parents(journal/'lock')
    fd=os.open(journal/'lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'r+') as lock:
        st=os.fstat(lock.fileno());require(stat.S_ISREG(st.st_mode) and st.st_uid==0 and st.st_nlink==1 and not st.st_mode&0o077,'coupled lock custody differs')
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        prefix=journal/(args.operation_id+'.'+args.action)
        def phase(label):return prefix.with_name(prefix.name+'.'+label+'.json')
        def bind(receipt):require(receipt['manifest_sha256']==args.manifest_sha256 and receipt['baseline_sha256']==args.baseline_sha256,'coupled original binding differs')
        if phase('terminal').exists():
            value=json.loads(n.read(phase('terminal'),root=True));bind(value);verify_selected(n,rows,args.action)
            require(normal_rows()==baseline['normal_rows'],'new normal originals require explicit recovery')
            verify_retained(n,baseline)
            postcondition(n,m,rows,native_rows,baseline,args.action)
            if args.action=='apply':transformer.verify_readback(n.read(ENVELOPE,root=True,maximum=2*1024*1024),
                json.loads(n.read(journal/(args.operation_id+'.profile-original.json'),root=True)),source_root=AUTHORITY,expected_code_sha256=m['authority_release_sha256'])
            publish(n,phase('readback'),value);print(json.dumps(value));return
        before={unit:role(unit) for unit in UNITS}
        if phase('intent').exists():
            bind(json.loads(n.read(phase('intent'),root=True)))
            require(phase('stopped').exists() and stopped(),'coupled interrupted outcome requires original reconciliation')
        elif args.action=='apply':
            n.live(baseline['native']);check_files(n,rows,planned=m.get('directories',()))
            require(before==baseline['roles'] and normal_rows()==baseline['normal_rows'],'coupled current originals changed')
            sockets({'expected_sockets':baseline['expected_sockets']},before)
            verify_retained(n,baseline)
            candidate,profile_receipt=root_profile(n,m,args.bundle,transformer,profile,args.operation_id)
            # Sensitive incumbent/candidate envelopes never enter user custody.
            for side,raw in [('before',n.read(ENVELOPE,root=True)),('after',candidate)]:
                path=journal/(args.operation_id+'.envelope.'+side)
                fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o400)
                with os.fdopen(fd,'wb') as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
            n.record(journal/(args.operation_id+'.profile-original.json'),profile_receipt)
            rollback_dir=journal/(args.operation_id+'.rollback-files');rollback_dir.mkdir(mode=0o700)
            for row,path,old,new in rows:
                if old is not None:
                    leaf=rollback_dir/digest(str(path).encode())
                    fd=os.open(leaf,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o400)
                    with os.fdopen(fd,'wb') as stream:stream.write(old);stream.flush();os.fsync(stream.fileno())
            rollback_fd=os.open(rollback_dir,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
            try:os.fsync(rollback_fd)
            finally:os.close(rollback_fd)
            n.record(phase('rollback-prepared'),{'manifest_sha256':args.manifest_sha256,'members':{str(path):digest(old) if old is not None else None for row,path,old,new in rows}})
            n.record(phase('intent'),{'manifest_sha256':args.manifest_sha256,'baseline_sha256':args.baseline_sha256,'roles':before})
        else:
            apply=journal/(args.operation_id+'.apply')
            def original(label):return apply.with_name(apply.name+'.'+label+'.json')
            require(original('intent').exists() and original('stopped').exists(),'rollback requires same coupled original')
            bind(json.loads(n.read(original('intent'),root=True)))
            require(normal_rows()==baseline['normal_rows'],'new normal originals forbid bootstrap rollback; preserve database')
            verify_retained(n,baseline)
            if not stopped():
                qualified=original('qualified')
                if qualified.exists():
                    require(json.loads(n.read(qualified,root=True))['roles']==before,'qualified successor identity changed')
                else:
                    for unit,current in before.items():
                        if current['MainPID']=='0':continue
                        started_role=original('started-'+unit)
                        require(started_role.exists() and json.loads(n.read(started_role,root=True))['role']==current,
                                'partial live successor identity is unbound')
                verify_selected(n,rows,'apply')
            check_files(n,rows,mixed=True)
            n.record(phase('intent'),{'manifest_sha256':args.manifest_sha256,'baseline_sha256':args.baseline_sha256,'roles':before})
        try:
            for unit in STOP_ORDER:
                if role(unit)['MainPID']!='0':subprocess.run(['/usr/bin/systemctl','stop',unit],check=True,timeout=120)
            require(stopped(),'coupled stop outcome uncertain')
            if not phase('stopped').exists():n.record(phase('stopped'),{'roles':{unit:role(unit) for unit in UNITS}})
            require(normal_rows()==baseline['normal_rows'],'normal originals changed during quiescence')
            verify_retained(n,baseline)
            make_directories(n,m.get('directories',[]))
            check_files(n,rows,mixed=True);write_files(n,rows,args.action)
            envelope=n.read(journal/(args.operation_id+'.envelope.'+('after' if args.action=='apply' else 'before')),root=True,maximum=2*1024*1024)
            expected=(m['profile']['before_sha256'],digest(n.read(journal/(args.operation_id+'.envelope.after'),root=True,maximum=2*1024*1024)))
            require(digest(n.read(ENVELOPE,root=True,maximum=2*1024*1024)) in expected,'receiver envelope outcome uncertain')
            if n.read(ENVELOPE,root=True,maximum=2*1024*1024)!=envelope or n.metadata(ENVELOPE)!=m['profile']['envelope_metadata']:
                n.replace(ENVELOPE,envelope,m['profile']['envelope_metadata'])
            subprocess.run(['/usr/bin/systemctl','daemon-reload'],check=True,timeout=30)
            verify_selected(n,rows,args.action)
            n.protected_sources([(row,path,new,old) for row,path,old,new in rows],args.action)
            require(n.read(ENVELOPE,root=True,maximum=2*1024*1024)==envelope,'receiver profile bytes differ before start')
            if not phase('files').exists():n.record(phase('files'),{'manifest_sha256':args.manifest_sha256})
            for unit in START_ORDER:
                subprocess.run(['/usr/bin/systemctl','start',unit],check=True,timeout=120)
                if not phase('started-'+unit).exists():n.record(phase('started-'+unit),{'role':role(unit)})
            after={unit:role(unit) for unit in UNITS}
            if not phase('started').exists():n.record(phase('started'),{'roles':after})
            deadline=time.monotonic()+60
            while True:
                try:
                    after,holds=postcondition(n,m,rows,native_rows,baseline,args.action)
                    require(all(value['InvocationID']!=before[unit]['InvocationID'] for unit,value in after.items()),'coupled predecessor session unexpectedly survived')
                    break
                except Exception:
                    if time.monotonic()>=deadline:raise
                    time.sleep(1)
            if not phase('qualified').exists():n.record(phase('qualified'),{'roles':after})
            if args.action=='apply':transformer.verify_readback(n.read(ENVELOPE,root=True,maximum=2*1024*1024),
                json.loads(n.read(journal/(args.operation_id+'.profile-original.json'),root=True)),source_root=AUTHORITY,expected_code_sha256=m['authority_release_sha256'])
            result={'schema':'uif.foo-normal-install-readback/1','mode':'coupled-normal','configuration_only':False,
              'status':'installed-paused' if args.action=='apply' else 'rolled-back-paused','direction':args.action,
              'operation_id':args.operation_id,'manifest_sha256':args.manifest_sha256,'baseline_sha256':args.baseline_sha256,
              'runtime_source_commit':m.get('runtime_source_commit') if args.action=='apply' else m.get('predecessor_runtime_source_commit'),
              'implementation_base_commit':m['source_commit'] if args.action=='apply' else m['predecessor_source_commit'],
              'source_kind':m.get('source_kind','bootstrap-composite'),
              'source_closure_sha256':m['source_closure_sha256'] if args.action=='apply' else m['predecessor_source_closure_sha256'],'roles':after,'holds':holds,
              'selected_files':{str(path):digest(new if args.action=='apply' else old) for row,path,old,new in rows
                               if (new if args.action=='apply' else old) is not None and row.get('native_readable') is True},
              'rollback_original':{'operation_id':args.operation_id,'manifest_sha256':args.manifest_sha256,
                  'phase_receipt_sha256':digest(n.read(journal/(args.operation_id+'.apply.rollback-prepared.json'),root=True))}}
            n.record(phase('terminal'),result);publish(n,phase('readback'),result);print(json.dumps(result))
        except BaseException as exc:
            print(json.dumps({'status':'outcome-uncertain','operation_id':args.operation_id,'error_type':type(exc).__name__}));raise


if __name__=='__main__':main()
