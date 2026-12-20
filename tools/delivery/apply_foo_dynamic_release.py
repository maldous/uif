#!/usr/bin/env python3
"""Bounded Foo Native-only bootstrap installer; preflight is read-only.

The host owner installs this reviewed script in protected root custody before
using apply/rollback. This is not an authority grant or a general shell runner.
It never modifies runtime DBs, originals, enrollment, controls or service units.
"""
import argparse
import ast
import importlib
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen

STAGE = Path('/opt/uif-stokowski/uif1313-normal-local-authority-7d054c2')
PACKAGE = STAGE / 'venv/lib/python3.12/site-packages/uif'
MAINTENANCE = Path('/opt/uif-stokowski/uif1359-local-maintenance-7d054c2')
SELECTION = Path('/var/lib/uif-stokowski/commissioned-normal/selection.json')
UNIT = 'stokowski-foo.service'
JOURNAL = SELECTION.parent / 'dynamic-release'


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(',',':')).encode()


def metadata(path):
    info=path.lstat()
    try: acl=os.getxattr(path,'system.posix_acl_access',follow_symlinks=False).hex()
    except OSError as exc:
        import errno
        if exc.errno not in (errno.ENODATA,errno.ENOTSUP): raise
        acl=None
    return {'uid':info.st_uid,'gid':info.st_gid,'mode':stat.S_IMODE(info.st_mode),'acl':acl}


def require(ok, why):
    if not ok:
        raise ValueError(why)


def digest(raw):
    return sha256(raw).hexdigest()


def read(path, *, maximum=4*1024*1024, root=False, absent=False):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        if absent:
            return None
        raise
    with os.fdopen(fd,'rb') as stream:
        before = os.fstat(stream.fileno())
        require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1 and before.st_size <= maximum
                and (not root or before.st_uid == 0 and not before.st_mode & 0o022), 'unsafe file custody')
        raw = stream.read(maximum+1)
        after = os.fstat(stream.fileno())
        require(len(raw)==before.st_size and (before.st_dev,before.st_ino,before.st_mtime_ns,before.st_ctime_ns)==
                (after.st_dev,after.st_ino,after.st_mtime_ns,after.st_ctime_ns), 'input changed while reading')
        return raw


def protected_parents(path):
    for parent in reversed(path.parents):
        info = parent.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022,
                'unprotected target parent')


def target(member):
    if member == 'launch.py':
        return STAGE / member
    if member == 'selection.json':
        return SELECTION
    if re.fullmatch(r'assess/ordinary_assessment_site[.][a-z0-9_-]+[.]py', member):
        return MAINTENANCE / Path(member).name
    if member in ('package/stokowski_cloudflare/ordinary_owner_dispatch.py',
                  'package/stokowski_cloudflare/ordinary_provisioning_caller.py'):
        return PACKAGE / member.removeprefix('package/')
    # Only Python modules in this existing UIF package. No arbitrary absolute,
    # adjacent-package, filesystem, service-unit or authority receiver targets.
    if re.fullmatch(r'package/(?:stokowski_cloudflare/)?(?:stokowski_[a-z0-9_]+|provider_pool|native_composition|launcher|ordinary_grant_caller|ordinary_owner_runtime)[.]py', member):
        return PACKAGE / member.removeprefix('package/')
    raise ValueError('unsupported fixed release member')


def bundle(directory, expected):
    require(re.fullmatch('[0-9a-f]{64}', expected) is not None, 'manifest pin required')
    raw = read(directory/'manifest.json',maximum=1024*1024)
    require(digest(raw)==expected, 'manifest pin differs')
    manifest = json.loads(raw)
    require(manifest['schema']=='uif.foo-dynamic-release/1' and manifest['installed'] is False
            and manifest['state_effects'] is False, 'unsupported release manifest')
    rows=[]
    seen=set()
    for effect in manifest['effects']:
        member=effect['member']
        destination=target(member)
        require(member not in seen and str(destination)==effect['target'], 'duplicate or unbounded target')
        seen.add(member)
        forward=read(directory/'forward'/member)
        require(digest(forward)==effect['after_sha256'], 'forward payload pin differs')
        rollback=None
        if effect['before_sha256'] is not None:
            rollback=read(directory/'rollback'/member)
            require(digest(rollback)==effect['before_sha256'], 'rollback payload pin differs')
        for key in ('after_metadata','before_metadata'):
            meta=effect.get(key)
            require((meta is None and key=='before_metadata' and rollback is None)
                    or type(meta) is dict and set(meta)=={'uid','gid','mode','acl'}
                    and meta['uid']==0 and type(meta['gid']) is int and meta['gid']>=0
                    and type(meta['mode']) is int and 0<meta['mode']<=0o777 and not meta['mode']&0o022,
                    'unsafe or missing target metadata')
        if rollback is None and effect['member'].startswith('assess/'):
            require(effect['after_metadata']=={'uid':0,'gid':1000,'mode':0o440,'acl':None},
                    'new protected site custody differs')
        rows.append((effect,destination,forward,rollback))
    require({'launch.py','selection.json'} <= seen and any(v.startswith('assess/') for v in seen),
            'incomplete paired release')
    # All reads are buffered before the first privileged write.
    return rows


def held(snapshot):
    require(type(snapshot) is dict and snapshot.get('queued')==[], 'queued work exists or state unknown')
    projects=snapshot.get('projects',[])
    require(projects and len({p['name'] for p in projects})==len(projects)
            and all(p['paused'] is True for p in projects), 'paused controls differ')
    require(all(p['counts']['tracked_tasks']==0 and p['counts']['queued']==0 for p in projects),
            'tracked tasks or queued work exist')
    pool=snapshot.get('pool')
    require(type(pool) is dict and pool['global_running']==0 and all(p['running']==0 for p in pool['projects']),
            'actual pool reservations exist or are unknown')
    running=snapshot.get('running',[])
    require(all(r['status']=='settling' for r in running), 'active execution exists')
    originals=sorted([r['project_name'],r['issue_id'],r['issue_identifier'],r['session_id'],r['status'],r['state_name']]
                     for r in running)
    retries=sorted([r['project_name'],r['issue_id'],r['issue_identifier'],r['attempt'],r['error']]
                   for r in snapshot.get('retrying',[]))
    # Only digests leave the private runtime read; no issue/session IDs in source,
    # output or journals. The operation's independently pinned baseline is authority.
    return {'held_count':len(originals),'held_sha256':digest(canonical(originals)),
            'retry_count':len(retries),'retry_sha256':digest(canonical(retries)),
            'paused_projects':sorted(p['name'] for p in projects),
            'pool_sha256':digest(canonical(pool)), 'actual_reservations':0,'tracked_tasks':0}


def listener(pid):
    # Bind the uncredentialed loopback UI response to the exact systemd Native
    # process through its kernel socket inode; a separate local server is refused.
    sockets=set()
    for line in Path('/proc/net/tcp').read_text().splitlines()[1:]:
        fields=line.split()
        if fields[1]=='0100007F:1075' and fields[3]=='0A':
            sockets.add('socket:['+fields[9]+']')
    require(len(sockets)==1 and any(os.readlink(fd) in sockets
            for fd in (Path('/proc')/str(pid)/'fd').iterdir()
            if fd.is_symlink()), 'status listener is not owned by selected Native PID')


def live(baseline=None, expected_roster=None):
    # Local status is corroboration; installation still checks protected selector,
    # package pins and kernel-reported systemd process separately.
    before=process()
    require((Path('/proc')/before['MainPID']).stat().st_uid==1000,'Native process UID changed')
    require(int(before['MainPID'])>0,'Native status process absent')
    listener(before['MainPID'])
    with urlopen('http://127.0.0.1:4213/api/v1/state',timeout=5) as response:
        result=held(json.loads(response.read(4*1024*1024)))
    require(process()==before,'Native status process changed')
    if baseline is not None:
        require(result==baseline['holds'],'held baseline changed')
        require(unit()==baseline['unit'],'effective unit changed')
        require(workflows()==baseline['workflows'],'loaded workflow selection changed')
        startup_compatible(baseline['startup'],startup_witness())
        current_roster=roster_readback(expected_roster or baseline['roster'])
        # Current model rows may legitimately withdraw or rotate. Source wiring
        # is verified by the process-bound startup witness, not frozen rows.
        require(current_roster['per_attempt_checked'] is False,'roster availability claim unexpected')
    return result


def process():
    result=subprocess.run(['/usr/bin/systemctl','show',UNIT,'-p','MainPID','-p','InvocationID'],
                          check=True,capture_output=True,text=True,timeout=10)
    value=dict(line.split('=',1) for line in result.stdout.splitlines())
    require(value.keys()=={'MainPID','InvocationID'} and value['MainPID'].isdigit(), 'unit identity unavailable')
    return value


def unit():
    fields=('ExecStart','User','Group','WorkingDirectory','DropInPaths','FragmentPath','UMask','Restart')
    result=subprocess.run(['/usr/bin/systemctl','show',UNIT,*[v for key in fields for v in ('-p',key)]],
                          check=True,capture_output=True,text=True,timeout=10)
    values=dict(line.split('=',1) for line in result.stdout.splitlines())
    # ExecStart embeds variable process timestamps; retain only actual argv/path.
    match=re.search(r'path=([^;]+).*argv\[\]=([^;]+)',values['ExecStart'])
    require(match is not None and str(STAGE/'launch.py') in match[2],'unexpected effective Native launcher')
    values['ExecStart']=[match[1].strip(),match[2].strip()]
    require(values['User']=='user','Native service owner changed')
    return values


def roster_readback(expected=None):
    reader=PACKAGE/'stokowski_roster_readback.py'
    quota=PACKAGE/'quota_handoff.py'
    protected_parents(reader)
    pins={'reader_sha256':digest(read(reader,root=True)), 'quota_sha256':digest(read(quota,root=True))}
    if expected is not None:
        require(all(expected[k]==v for k,v in pins.items()),'selected roster reader source changed')
    sys.path.insert(0,str(PACKAGE.parent))
    try:
        import uif.stokowski_roster_readback as observer
        observer=importlib.reload(observer)
        observed=observer.read_live(now=time.time())
    finally: sys.path.pop(0)
    require(observed['per_attempt_checked'] is False and observed['truncated'] is False,
            'unqualified or truncated roster observation')
    from collections import Counter
    counts=Counter((row['role'],row['state']) for row in observed['routes'])
    sources=sorted(set((row['provider'],row['client'],row['source'],row['role']) for row in observed['routes']))
    return {**pins,'source_roles':sources,'source_roles_sha256':digest(canonical(sources)),
            'role_state_counts':[[*key,count] for key,count in sorted(counts.items())],
            'per_attempt_checked':False,'snapshot_age_seconds':observed['snapshot_age_seconds']}


def startup_compatible(before,after):
    require(after['native_listener']==before['native_listener'],'essential Native listener binding changed')
    require(after.get('runtime_bound') is True,'managed provider runtime did not bind')
    require(set(before['provider_wiring'])<=set(after['provider_wiring']),
            'previously mounted provider source wiring disappeared')
    # Configured membership, current rows and transient provider holds are
    # observations, not immutable release identity or per-attempt entitlement.
    return {'provider_holds':after.get('provider_holds',[]),'membership_may_change':True}


def startup_witness():
    identity=process()
    stamp=subprocess.run(['/usr/bin/systemctl','show',UNIT,'-p','ExecMainStartTimestampMonotonic','--value'],
                         check=True,capture_output=True,text=True,timeout=10).stdout.strip()
    require(stamp.isdigit(),'startup time unavailable')
    began=time.time()-time.monotonic()+int(stamp)/1_000_000
    command=['/usr/bin/journalctl','_SYSTEMD_INVOCATION_ID='+identity['InvocationID'],
             '--since','@'+str(int(began)-2),'--until','@'+str(int(began)+90),
             '--output=json','--output-fields=MESSAGE,_PID,_SYSTEMD_INVOCATION_ID','--no-pager','--lines=+1000']
    output=subprocess.run(command,check=True,capture_output=True,text=True,timeout=12).stdout
    require(len(output)<=2*1024*1024,'startup journal exceeds bounded witness')
    messages=[]
    for line in output.splitlines():
        entry=json.loads(line)
        if entry.get('_PID')==identity['MainPID'] and entry.get('_SYSTEMD_INVOCATION_ID')==identity['InvocationID']:
            messages.append(entry['MESSAGE'])
    joined=' '.join(message.strip() for message in messages)
    matched=re.search(r'Stokowski provider roster.{0,160}?configured:\s*(\(.*?\))',joined)
    require(matched is not None,'process-bound configured roster witness missing')
    roster=ast.literal_eval(matched[1])
    require(type(roster) is tuple and roster and len(set(roster))==len(roster)
            and all(type(v) is str for v in roster),'startup roster witness malformed')
    listeners=[]
    for message in messages:
        try: entry=json.loads(message)
        except (ValueError,TypeError): continue
        if type(entry) is dict and entry.get('event')=='listeners_bound' and entry.get('role')=='native':
            require(entry.get('uid')==1000 and entry.get('gid')==1000,'Native role listener owner changed')
            listeners.append({k:entry[k] for k in ('role','uid','gid','installation_sha256','release_binding_sha256')})
    require(len(listeners)==1,'exact Native role listener receipt missing')
    feeds=sorted(tag for tag in ('UIF OpenAI capped assessment feed mounted',
                               'UIF Workers Free Assess model-set feed mounted',
                               'UIF dedicated Codex assessment bound through included-quota adapter',
                               'UIF provider-neutral roster installed; existing enrolled bindings retained') if tag in joined)
    provider_tags={
        'openai-responses-capped':('UIF OpenAI capped assessment feed mounted','UIF capped OpenAI assessment unavailable:'),
        'cloudflare':('UIF Workers Free Assess model-set feed mounted','UIF Workers Free assessment source unavailable:',
                      'UIF Workers Free assessment feed unavailable:'),
        'codex':('UIF dedicated Codex assessment bound through included-quota adapter',
                 'UIF dedicated Codex assessor not bound:','UIF stock assessment catalogue unavailable:'),
        'openrouter':('UIF ordinary OpenRouter assessment bound:','UIF OpenRouter assessment lineage unavailable:',
                      'UIF OpenRouter assessment catalogue unavailable:','UIF OpenRouter assessment authority unavailable:'),
    }
    wiring=sorted(provider for provider,tags in provider_tags.items() if any(tag in joined for tag in tags))
    holds=sorted(provider for provider,tags in provider_tags.items() if any(tag in joined for tag in tags[1:]))
    require(process()==identity,'startup process changed during witness')
    return {'provider_wiring':wiring,'provider_holds':holds,
            'runtime_bound':'UIF provider-neutral roster installed; existing enrolled bindings retained' in joined,
            'roster_sha256' :digest(canonical(roster)),'configured_roster_count':len(roster),
            'native_listener':listeners[0],'mounted_feed_messages':feeds}


def workflows():
    with urlopen('http://127.0.0.1:4213/api/v1/studio',timeout=5) as response:
        studio=json.loads(response.read(4*1024*1024))
    selected={key:studio[key] for key in ('workflow_path','selected_workflow','workflows','entry_state','states','routing')}
    require(selected['workflow_path']==str(STAGE/'workflow/workflow.yaml'),'unexpected loaded workflow path')
    return {'loaded_sha256':digest(canonical(selected)),
            'file_sha256':digest(read(STAGE/'workflow/workflow.yaml',root=True)),
            'retained_startup_sha256':digest(read(STAGE/'retained-startup.json',root=True))}


def preimages(rows, action):
    states=[]
    for effect,path,forward,rollback in rows:
        protected_parents(path)
        current=read(path,root=True,absent=True)
        pin=digest(current) if current is not None else None
        if action=='apply':
            require(pin==effect['before_sha256'], 'forward preimage differs: '+effect['member'])
        else:
            require(pin in (effect['before_sha256'],effect['after_sha256']), 'rollback target uncertain: '+effect['member'])
        if current is not None:
            expected_meta=effect['before_metadata'] if pin==effect['before_sha256'] else effect['after_metadata']
            require(metadata(path)==expected_meta,'target metadata changed: '+effect['member'])
        states.append(pin)
    return states


def protected_sources(rows,action):
    proposed={str(path):(forward if action=='apply' else rollback)
              for effect,path,forward,rollback in rows if action=='apply' or rollback is not None}
    def member(path):
        return proposed.get(str(path)) if str(path) in proposed else read(path,root=True)
    selected=json.loads(member(SELECTION))
    require(selected['stage']==str(STAGE) and selected['unit']==UNIT
            and selected['schema']=='uif.stokowski-commissioned-normal/1','selected release binding differs')
    launcher=member(STAGE/'launch.py')
    require(digest(launcher)==selected['launcher_sha256'],'selected launcher pin broken')
    for filename,key in [('venv/bin/python3.12','interpreter_sha256'),('selector-v1/remote-authority.json','authority_config_sha256')]:
        require(digest(read(STAGE/filename,root=True,maximum=128*1024*1024))==selected[key], 'protected startup pin broken')
    tree=ast.parse(launcher)
    for node in ast.walk(tree):
        if (isinstance(node,ast.For) and isinstance(node.target,ast.Tuple)
                and [n.id if isinstance(n,ast.Name) else None for n in node.target.elts]==['_Name','_Pin']):
            for name,pin in ast.literal_eval(node.iter):
                require(digest(member(PACKAGE/'stokowski_cloudflare'/(name+'.py')))==pin,'guarded adapter pin broken')
        if (isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id=='_module_bytes'
                and len(node.args)==2 and all(isinstance(v,ast.Constant) and type(v.value) is str for v in node.args)):
            name,pin=[v.value for v in node.args]
            require(re.fullmatch('[a-zA-Z0-9_.-]+[.]py',name) is not None,'unsafe pinned owner member')
            require(digest(member(MAINTENANCE/name))==pin,'protected owner source pin broken')
    return {'selected_launcher_sha256':digest(launcher),'authority_config_sha256':selected['authority_config_sha256']}


def expected_roster_sources(rows,action,baseline):
    result=dict(baseline['roster'])
    for effect,path,forward,rollback in rows:
        if path==PACKAGE/'stokowski_roster_readback.py':
            result['reader_sha256']=effect['after_sha256' if action=='apply' else 'before_sha256']
        if path==PACKAGE/'quota_handoff.py':
            result['quota_sha256']=effect['after_sha256' if action=='apply' else 'before_sha256']
    return result


def acknowledged_recovery(previous, manifest_pin, baseline_pin, current_pid, stopped_receipt):
    require(previous['manifest_sha256']==manifest_pin and previous['baseline_sha256']==baseline_pin,
            'original input binding differs')
    require(current_pid=='0' and stopped_receipt,'original stop outcome uncertain')
    return previous['holds']


def bound_successor_recovery(previous, started, manifest_pin, baseline_pin, current, files_receipt, stopped_receipt):
    require(previous['manifest_sha256']==manifest_pin and previous['baseline_sha256']==baseline_pin,
            'rollback original binding differs')
    require(files_receipt and stopped_receipt and type(started) is dict
            and started.get('process')==current and int(current['MainPID'])>0
            and bool(current['InvocationID']),'live successor is not bound to this acknowledged original')
    return previous['holds']


def selected_postimages(rows,action):
    for effect,path,forward,rollback in rows:
        if action=='rollback' and rollback is None:
            require(not path.exists(),'rollback did not restore prior absence')
            continue
        value=forward if action=='apply' else rollback
        require(read(path,root=True)==value,'selected postimage differs: '+effect['member'])
        require(metadata(path)==effect['after_metadata' if action=='apply' else 'before_metadata'],
                'selected postimage custody differs')


def replace(path,raw,meta):
    protected_parents(path)
    fd,temp=tempfile.mkstemp(prefix='.dynamic-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as stream:
            os.fchown(stream.fileno(),meta['uid'],meta['gid'])
            try: os.removexattr(temp,'system.posix_acl_access',follow_symlinks=False)
            except OSError as exc:
                import errno
                if exc.errno not in (errno.ENODATA,errno.ENOTSUP): raise
            os.fchmod(stream.fileno(),meta['mode'])
            if meta['acl'] is not None:
                os.setxattr(temp,'system.posix_acl_access',bytes.fromhex(meta['acl']),follow_symlinks=False)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp,path)
        directory=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try: os.fsync(directory)
        finally: os.close(directory)
    finally:
        if os.path.exists(temp): os.unlink(temp)


def record(path,value):
    require(not path.exists(), 'original phase receipt already exists')
    raw=json.dumps(value,sort_keys=True,separators=(',',':')).encode()
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o400)
    with os.fdopen(fd,'wb') as stream:
        stream.write(raw); stream.flush(); os.fsync(stream.fileno())
    fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try: os.fsync(fd)
    finally: os.close(fd)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle',type=Path,required=True)
    parser.add_argument('--manifest-sha256',required=True)
    parser.add_argument('--operation-id',required=True)
    parser.add_argument('--baseline',required=True,type=Path)
    parser.add_argument('--baseline-sha256',required=True)
    parser.add_argument('--action',choices=('preflight','apply','rollback'),required=True)
    args=parser.parse_args()
    require(re.fullmatch('[0-9a-f]{64}',args.operation_id) is not None,'exact operation ID required')
    baseline_raw=read(args.baseline,maximum=65536)
    require(digest(baseline_raw)==args.baseline_sha256,'baseline pin differs')
    baseline=json.loads(baseline_raw)
    require(baseline['schema']=='uif.foo-dynamic-baseline/1','unsupported baseline')
    rows=bundle(args.bundle,args.manifest_sha256)
    protected_sources(rows,'apply' if args.action=='preflight' else args.action)
    expected_roster=expected_roster_sources(rows,'apply' if args.action=='preflight' else args.action,baseline)
    if args.action=='preflight':
        current=process()
        if current['MainPID']=='0':
            print(json.dumps({'status':'preflight-stopped-not-qualified','process':current,
                              'holds':'not-live-verified','preimages':preimages(rows,'rollback')})); return
        print(json.dumps({'status':'preflight-only','process':current,'holds':live(baseline),
                          'preimages':preimages(rows,'apply')})); return
    require(os.geteuid()==0,'protected root installer required')
    protected_parents(Path(__file__))
    read(Path(__file__),root=True)
    protected_parents(JOURNAL)
    JOURNAL.mkdir(mode=0o700,exist_ok=True)
    protected_parents(JOURNAL/'lock')
    fd=os.open(JOURNAL/'lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'r+') as lock:
        require(os.fstat(lock.fileno()).st_uid==0 and not os.fstat(lock.fileno()).st_mode&0o077,'unsafe release lock')
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        original=JOURNAL/(args.operation_id+'.'+args.action)
        terminal=original.with_suffix(original.suffix+'.terminal.json')
        intent=original.with_suffix(original.suffix+'.intent.json')
        if terminal.exists():
            prior=json.loads(read(terminal,root=True))
            require(prior['manifest_sha256']==args.manifest_sha256
                    and prior['baseline_sha256']==args.baseline_sha256,'original input binding differs')
            selected_postimages(rows,args.action)
            protected_sources(rows,args.action)
            live(baseline,expected_roster)
            print(json.dumps(prior)); return
        before=process()
        if intent.exists():
            previous=json.loads(read(intent,root=True))
            summary=acknowledged_recovery(previous,args.manifest_sha256,args.baseline_sha256,
                process()['MainPID'],original.with_suffix(original.suffix+'.stopped.json').exists())
        else:
            if args.action=='rollback':
                apply_original=JOURNAL/(args.operation_id+'.apply')
                prior=apply_original.with_suffix(apply_original.suffix+'.intent.json')
                stopped=apply_original.with_suffix(apply_original.suffix+'.stopped.json')
                require(prior.exists() and stopped.exists(),'rollback has no acknowledged same original')
                previous=json.loads(read(prior,root=True))
                if int(before['MainPID'])>0:
                    started=apply_original.with_suffix(apply_original.suffix+'.started.json')
                    files=apply_original.with_suffix(apply_original.suffix+'.files.json')
                    require(started.exists() and files.exists(),'live successor start/files not acknowledged')
                    summary=bound_successor_recovery(previous,json.loads(read(started,root=True)),
                        args.manifest_sha256,args.baseline_sha256,before,True,True)
                    selected_postimages(rows,'apply')
                else:
                    summary=acknowledged_recovery(previous,args.manifest_sha256,args.baseline_sha256,'0',True)
                # The failed successor UI is deliberately not a rollback gate.
                # Fixed unit identity, original phase evidence and protected
                # persistent startup inputs bind the specific reversible process.
                require(unit()==baseline['unit'],'effective unit changed')
                require(digest(read(STAGE/'workflow/workflow.yaml',root=True))==baseline['workflows']['file_sha256']
                        and digest(read(STAGE/'retained-startup.json',root=True))==baseline['workflows']['retained_startup_sha256'],
                        'recovery persistence changed')
            else:
                require(int(before['MainPID'])>0,'forward install requires verified live predecessor')
                summary=live(baseline)
            preimages(rows,args.action)
            record(intent,{'manifest_sha256':args.manifest_sha256,'baseline_sha256':args.baseline_sha256,
                           'action':args.action,'predecessor':before,'holds':summary})
        try:
            if process()['MainPID']!='0':
                subprocess.run(['/usr/bin/systemctl','stop',UNIT],check=True,timeout=120)
            require(process()['MainPID']=='0','Native stop outcome uncertain')
            stopped=original.with_suffix(original.suffix+'.stopped.json')
            if not stopped.exists(): record(stopped,{'process':process()})
            # Recheck all targets after quiescence. No writes if any custody changed.
            preimages(rows,'rollback')
            for effect,path,forward,rollback in rows:
                value=forward if args.action=='apply' else rollback
                if value is not None:
                    replace(path,value,effect['after_metadata'] if args.action=='apply' else effect['before_metadata'])
                elif path.exists():
                    # Restore recorded absence only for an exact owned postimage
                    # under the acknowledged original; never delete unknown work.
                    require(read(path,root=True)==forward and metadata(path)==effect['after_metadata'],
                            'new target changed before rollback removal')
                    path.unlink()
                    directory=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
                    try: os.fsync(directory)
                    finally: os.close(directory)
            files=original.with_suffix(original.suffix+'.files.json')
            if not files.exists(): record(files,{'manifest_sha256':args.manifest_sha256})
            subprocess.run(['/usr/bin/systemctl','start',UNIT],check=True,timeout=120)
            started=original.with_suffix(original.suffix+'.started.json')
            if not started.exists(): record(started,{'process':process()})
            deadline=time.monotonic()+35
            while True:
                try:
                    after=process()
                    require(int(after['MainPID'])>0 and after['InvocationID']!=before['InvocationID'],'replacement not verified')
                    summary=live(baseline,expected_roster)
                    selected_postimages(rows,args.action)
                    protected_sources(rows,args.action)
                    break
                except Exception:
                    if time.monotonic()>=deadline: raise
                    time.sleep(1)
            result={'status':'installed-paused' if args.action=='apply' else 'rolled-back-paused',
                    'manifest_sha256':args.manifest_sha256,'baseline_sha256':args.baseline_sha256,
                    'operation_id':args.operation_id,'process':after,'holds':summary,
                    'roster_observation':roster_readback(expected_roster)}
            record(terminal,result)
            print(json.dumps(result))
        except BaseException as exc:
            # No implicit retries/rollback. A possibly entered start or partial
            # write keeps the original intent and all preimages for reconciliation.
            print(json.dumps({'status':'outcome-uncertain','operation_id':args.operation_id,
                              'phase_receipts':str(original),'error_type':type(exc).__name__}))
            raise


if __name__=='__main__':
    main()
