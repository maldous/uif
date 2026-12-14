"""Read-only identity checks for a linked cold recovery under the original seal."""
from dataclasses import asdict
from time import sleep
from types import SimpleNamespace
from uif.handoff_store import digest, require
from uif.stokowski_cloudflare.remote_authority import protected_record
from uif.stokowski_foo_isolation_service_owner import _read_unit, _ROLES

ORDER=('accounting','feed','probe','native')


def bind_cold_group(*, operation_directory, group_terminal_sha256,
                    native_terminal_sha256, native_unit, read_unit=_read_unit):
    def originals():
        group=protected_record(operation_directory/'service-group-started-forward.json')
        native=protected_record(operation_directory/'native-started-forward.json')
        require(digest(group)==group_terminal_sha256 and digest(native)==native_terminal_sha256
                and set(group['states'])==set(_ROLES) and group['receipt']['started'] is True
                and native['receipt']['operation_sha256']==group['receipt']['operation_sha256']
                and native['receipt']['invocation']==native['process']['invocation'],'foo_cold_group_terminal')
        return group['states'],native['process']
    rows, old = originals()
    units={role:v[0]['unit'] for role,v in rows.items()}
    units['native']=native_unit
    previous={k:(v[0]['pid'],v[0]['invocation']) for k,v in rows.items()}
    previous['native']=(old['pid'],old['invocation'])
    require(len(set(units.values()))==len(units)
            and all(native_unit in rows[k][0]['part_of'] for k in ORDER[:-1])
            and all(len(rows[k])==1 for k in ORDER[:-1]),'foo_cold_group_linkage')

    def exact(unit, expected):
        for _ in range(8):
            current=read_unit(unit)
            actual=asdict(current)
            actual.update(processes=list(current.processes),part_of=list(current.part_of))
            if actual==expected:
                return
            require(set(expected['processes'])<set(current.processes)
                    and dict(actual,processes=expected['processes'])==expected,'foo_cold_group_changed')
            sleep(.04)
        require(False,'foo_cold_group_children')

    def verify(phase,live,parked=None,*,accounting_repair=False):
        if parked is not None:
            allowed=(set(ORDER[:-1]),) if accounting_repair is True else ({'feed','probe'},{'probe'})
            require(phase=='native' and type(parked) is dict and set(parked) in allowed
                    and all(live[k]==v for k,v in parked.items()),'foo_cold_parked_scope')
        require(phase in ('initial','stopped',*ORDER) and type(live) is dict,'foo_cold_group_phase')
        count=ORDER.index(phase)+1 if phase in ORDER else 0
        require(set(live)==set(ORDER[:count]) and originals()==(rows,old),'foo_cold_group_scope')
        for k,items in rows.items():
            if k not in ORDER or phase=='initial':
                for item in items:
                    exact(item['unit'],item)
        for k in ORDER:
            unit=units[k]
            if parked and k in parked:
                value=read_unit(unit)
                require(value.unit==unit and not value.pid and not value.processes and not value.job
                        and value.invocation==parked[k][1] and value.group in ('','/system.slice/'+unit)
                        and ((value.active,value.sub)==('inactive','dead') or
                             k=='feed' and (value.active,value.sub)==('failed','failed')),
                        'foo_cold_parked_changed')
                continue
            if k=='native':
                value=read_unit(unit)
                require(value.unit==unit and not value.job and not value.part_of,'foo_cold_native')
            if phase!='initial' and k not in live:
                value=read_unit(unit)
                require(value.unit==unit and not value.job and not value.pid and not value.processes
                        and value.invocation in ('',previous[k][1])
                        and ((value.active,value.sub)==('inactive','dead') or (
                            k=='feed' and (value.active,value.sub)==('failed','failed')
                            and value.invocation==previous[k][1]))
                        and value.group in ('','/system.slice/'+unit),
                        'foo_cold_group_parked')
                continue
            pid,inv=previous[k] if phase=='initial' else live[k]
            require(pid>0 and inv and (phase=='initial' or (pid!=previous[k][0]
                    and inv!=previous[k][1])),'foo_cold_group_incarnation')
            if k=='native':
                require((value.pid,value.invocation)==(pid,inv) and value.active=='active'
                        and value.sub=='running' and value.group=='/system.slice/'+unit
                        and pid in value.processes,'foo_cold_native')
            elif phase!='initial':
                exact(unit,dict(rows[k][0],pid=pid,invocation=inv,processes=[pid]))
        return True
    return SimpleNamespace(verify=verify,units=units,previous=previous)
