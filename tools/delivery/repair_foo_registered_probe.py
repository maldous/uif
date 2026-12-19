"""One separately enrolled Probe reader correction under a verified cold registration."""
from hashlib import sha256
import os
from pathlib import Path
from time import sleep

from uif.handoff_store import Hold, digest, require
from uif.stokowski_cloudflare.remote_authority import protected_record
from uif.stokowski_foo_isolation_artifacts import _read, _json
from uif.stokowski_foo_isolation_file_switch import _write
from uif.stokowski_foo_isolation_service_owner import _read_unit, _start, _stop
from tools.delivery.repair_foo_partial_start import _put

MODULES=('stokowski_foo_independent_probe_service.py','stokowski_foo_probe_site.py')
PAIR=('feed','probe')


def images(directory,manifest_path,manifest_pin,payloads):
    require(set(payloads)==set(MODULES),'foo_probe_patch_scope')
    manifest=_json(_read(manifest_path,manifest_pin))
    root=directory.parent.parent/directory.name/'forward'/'src'/'uif'
    files={}
    for name in MODULES:
        path=str(root/name)
        row=manifest['members'][path]['forward']
        old=row['artifact']['sha256']
        raw=_read(row['artifact']['path'],old,row['custody'])
        require(_read(path,old,row['custody'])==raw and raw!=payloads[name],
                'foo_probe_patch_preimage')
        compile(payloads[name],name,'exec',dont_inherit=True)
        files[name]=dict(target=path,before=old,after=sha256(payloads[name]).hexdigest(),
                         custody=row['custody'])
    return files


class ProbeCorrection:
    def __init__(self,cold,folder,approval,pin,files):
        require(cold.phase=='native' and cold.passed and cold.consumed and not cold.qualified
                and cold.correction is None and not cold.parked
                and folder.parent==cold.folder.parent and not os.path.lexists(folder)
                and digest(approval)==pin and approval['schema']=='uif.foo-probe-correction/1'
                and approval['authorization'] and approval['operation']==cold.directory.name
                and approval['registered']==cold.pins['registered']
                and approval['repair']==cold.terminal_sha256 and approval['previous']==cold.live
                and approval['images']==files and set(files)==set(MODULES)
                and approval['order']==list(PAIR),'foo_probe_patch_approval')
        self.cold,self.files,self.folder=cold,files,folder
        self.approval,self.pin=approval,pin
        self.placed=set()
        self.receipts={}

    def verify(self):
        require(digest(self.approval)==self.pin and self.approval['images']==self.files
                and self.approval['registered']==self.cold.pins['registered']
                and all(digest(protected_record(self.folder/(k+'.json')))==v
                        for k,v in tuple(self.receipts.items())),'foo_probe_patch_receipts')
        for name,row in self.files.items():
            _read(row['target'],row['after' if name in self.placed else 'before'],row['custody'])
        return True

    def project(self,members):
        self.verify()
        updated=dict(members)
        for name,row in self.files.items():
            path=row['target']
            require(name in self.placed and 'terminal' in self.receipts
                    and members[path]==dict(sha256=row['before'],custody=row['custody']),
                    'foo_probe_patch_preimage')
            updated[path]=dict(sha256=row['after'],custody=row['custody'])
        return updated

    def run(self,*,payloads,ready,check_scope,qualify,wait_ready,stop=_stop,start=_start,read=_read_unit):
        c=self.cold
        require(not self.receipts and c.correction is None and c._guard() and ready()
                and check_scope() and set(payloads)==set(MODULES)
                and all(sha256(payloads[k]).hexdigest()==self.files[k]['after'] for k in MODULES)
                and self.verify(),'foo_probe_patch_scope')
        self.folder.mkdir(mode=0o700)
        parent=os.open(self.folder.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:os.fsync(parent)
        finally:os.close(parent)
        c.correction=self
        def guard(staging=False):
            expected={k+'.json' for k in self.receipts}
            actual=set(os.listdir(self.folder))
            if staging:
                import re
                pending=actual-expected
                require(len(pending)==1 and re.fullmatch(r'[.]owner-repair-[a-f0-9]{32}',next(iter(pending))),
                        'foo_probe_patch_staging')
                actual-=pending
            require(self.verify() and c._guard() and ready() and check_scope() and actual==expected,
                    'foo_probe_patch_changed')
            return True
        def save(name,row):
            require(name not in self.receipts,'foo_probe_patch_replay')
            guard()
            _put(self.folder,name,row,lambda:guard(staging=True))
            self.receipts[name]=digest(row)
            print('probe correction receipt',name,self.receipts[name],flush=True)
        save('approval',self.approval)
        units={k:c.group.units[k] for k in PAIR}
        previous={k:list(c.live[k]) for k in PAIR}
        save('stop',dict(approval=self.pin,units=units,previous=previous))
        guard()
        # Probe Requires the feed. One stop job closes the pair together.
        stop(units['feed'])
        for _ in range(100):
            try:
                states={k:read(u) for k,u in units.items()}
                if all(not v.pid and not v.processes and not v.job and v.invocation==previous[k][1]
                       and ((v.active,v.sub)==('inactive','dead') or
                            k=='feed' and (v.active,v.sub)==('failed','failed')) for k,v in states.items()):
                    break
            except Hold as error:
                if str(error)!='foo_isolation_service_state':
                    raise
            sleep(.2)
        else:
            raise Hold('foo_probe_patch_stop_timeout')
        c.parked=dict(previous)
        c.probe_started.clear()
        save('stopped',dict(action=self.receipts['stop'],exits={k:[v.invocation,v.active,v.sub]
                                                               for k,v in states.items()}))
        save('placement',dict(approval=self.pin,images=self.files))
        for name,row in self.files.items():
            guard()
            _write(Path(row['target']),payloads[name],row['custody'])
            self.placed.add(name)
        guard()
        require(qualify(self.files) is True,'foo_probe_patch_qualification')
        save('placed',dict(action=self.receipts['placement'],images=digest(self.files)))
        for k,u in units.items():
            save('start-'+k,dict(approval=self.pin,role=k,unit=u,previous=previous[k],
                                 receipts=digest(self.receipts)))
            guard()
            start(u)
            v=read(u)
            require(v.unit==u and v.active=='active' and v.sub=='running' and v.pid in v.processes
                    and v.pid>0 and v.pid!=previous[k][0] and v.invocation
                    and v.invocation!=previous[k][1] and not v.job,'foo_probe_patch_start')
            c.live[k]=[v.pid,v.invocation]
            del c.parked[k]
            if k=='probe':
                c.probe_started.set()
            require(wait_ready(k,v) and ready(),'foo_probe_patch_unready')
            save('started-'+k,dict(action=self.receipts['start-'+k],owner=c.live[k]))
        save('terminal',dict(approval=self.pin,registered=c.pins['registered'],processes=c.live,
                             receipts=digest(self.receipts),images=digest(self.files)))
        c.terminal_sha256=self.receipts['terminal']
        guard()
