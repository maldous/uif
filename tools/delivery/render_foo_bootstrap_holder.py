"""Separate, operation-scoped systemd holder for coupled bootstrap on Foo.

Rendering has no effect. The sole release writer submits the exact transient
unit once. Read back that incarnation before launching the bootstrap installer.
Its MainPID binds the same receipt again before entering the issuer. Neither
a lost response nor a missing holder triggers acquisition here.
"""
from dataclasses import dataclass
import os
from pathlib import Path
import subprocess

from uif.effect_authority import pinned_sha
from uif.handoff_store import digest, require
from uif.stokowski_cloudflare.remote_authority import protected_record
from uif.stokowski_foo_admission_publication_transport import (
    ControlProcessIdentity, bind_control_systemd_identity,
)
from uif.stokowski_foo_held_transport import HeldReadBinding
from uif.stokowski_foo_isolation_artifacts import _path
from uif.stokowski_foo_isolation_service_owner import _read_unit
from tools.delivery.bind_foo_bootstrap_exclusion import (
    _owns_pair, _pair, _selected_installer, bind_foo_bootstrap_exclusion,
)

# No imports from the transport path. Authenticate the complete reviewed
# archive before exposing a sealed copy to the isolated interpreter.
_LOADER = """import fcntl,hashlib,os,stat,sys
if os.uname().nodename != 'foo' or os.getresuid() != (0,0,0): raise SystemExit(1)
with os.fdopen(os.open(sys.argv[1],os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb') as f:
 if not stat.S_ISREG(os.fstat(f.fileno()).st_mode): raise SystemExit(1)
 raw=f.read(16777217)
if len(raw)>16777216 or hashlib.sha256(raw).hexdigest()!=sys.argv[2]: raise SystemExit(1)
fd=os.memfd_create('uif-bootstrap-holder',os.MFD_CLOEXEC|os.MFD_ALLOW_SEALING)
if os.write(fd,raw)!=len(raw): raise SystemExit(1)
fcntl.fcntl(fd,fcntl.F_ADD_SEALS,fcntl.F_SEAL_WRITE|fcntl.F_SEAL_GROW|fcntl.F_SEAL_SHRINK|fcntl.F_SEAL_SEAL)
sys.path.insert(0,'/proc/self/fd/'+str(fd))
from tools.delivery.bind_foo_bootstrap_exclusion import serve_bootstrap_locks
serve_bootstrap_locks(holder_unit=sys.argv[3],installation_sha256=sys.argv[4],
 retirement_path=sys.argv[5],retirement_sha256=sys.argv[6],installer_profile=sys.argv[7],
 installer_profile_sha256=sys.argv[8],installer_unit=sys.argv[9])
"""


@dataclass(frozen=True)
class BootstrapHolder:
    operation_sha256: str
    installation_sha256: str
    bootstrap_unit: str
    installer_unit: str
    retirement_path: Path
    retirement_sha256: str
    installer_profile: Path
    installer_profile_sha256: str
    archive: Path
    archive_sha256: str

    def __post_init__(self):
        for pin in (self.operation_sha256, self.installation_sha256, self.retirement_sha256,
                    self.installer_profile_sha256, self.archive_sha256):
            pinned_sha(pin)
        for path in (self.archive, self.retirement_path, self.installer_profile):
            require(isinstance(path, Path) and _path(str(path)) == path and path.anchor == '/'
                    and all(c.isascii() and (c.isalnum() or c in '/._-') for c in str(path)),
                    'foo_holder_path')
        for name in (self.bootstrap_unit, self.installer_unit):
            bind_control_systemd_identity(name)
        require(len({self.unit,self.bootstrap_unit,self.installer_unit}) == 3
                and len({self.archive,self.retirement_path,self.installer_profile}) == 3,
                'foo_holder_binding')

    @property
    def unit(self):
        return 'uif-bootstrap-locks-' + self.operation_sha256 + '.service'

    def pair_arguments(self):
        return dict(installation_sha256=self.installation_sha256,
                    retirement_path=self.retirement_path, retirement_sha256=self.retirement_sha256,
                    installer_profile=self.installer_profile, installer_profile_sha256=self.installer_profile_sha256,
                    installer_unit=self.installer_unit)

    def command(self):
        return ('/usr/bin/python3','-I','-B','-S','-c',_LOADER,str(self.archive),self.archive_sha256,
                self.unit,self.installation_sha256,str(self.retirement_path),self.retirement_sha256,
                str(self.installer_profile),self.installer_profile_sha256,self.installer_unit)

    def launch(self):
        """Return argv only. The service must survive a client disconnect."""
        return ('/usr/bin/systemd-run','--quiet','--service-type=exec','--expand-environment=no',
                '--unit='+self.unit,'--property=ProtectSystem=strict','--property=PrivateNetwork=yes',
                '--property=NoNewPrivileges=yes','--property=Restart=no','--property=RuntimeMaxSec=infinity',
                *self.command())


def _policy(unit):
    fields = dict(Restart='no',RuntimeMaxUSec='infinity',Type='exec',Transient='yes',
                  PartOf='',BindsTo='',StopWhenUnneeded='no',NoNewPrivileges='yes',
                  PrivateNetwork='yes',ProtectSystem='strict')
    raw = subprocess.check_output(('/usr/bin/systemctl','show',unit,'--no-pager','--all',
            '--property='+','.join(fields)),text=True,timeout=5,stdin=subprocess.DEVNULL)
    lines = raw.splitlines()
    require(len(lines) == len(fields) and dict(line.split('=',1) for line in lines) == fields,
            'foo_holder_lifetime')


def observe_holder(plan):
    """Read the pre-stop receipt. The ordinary installer must still be selected."""
    require(type(plan) is BootstrapHolder, 'foo_holder_binding')
    def selected():
        return _selected_installer(plan.installer_unit,plan.installer_profile,plan.installer_profile_sha256)
    return _observe(plan, selected)


def _observe(plan, read_installer):
    identity = bind_control_systemd_identity(plan.unit)
    selected = read_installer()
    expected = identity()
    pair = _pair(**plan.pair_arguments())
    for _ in range(2):
        state = _read_unit(plan.unit)
        require((state.pid,state.invocation) == (expected.pid,expected.invocation)
                and state.pid not in (os.getpid(),selected.pid) and state.processes == (state.pid,)
                and not state.job and not state.part_of and (state.active,state.sub) == ('active','running'),
                'foo_holder_process')
        _policy(plan.unit)
        raw = (Path('/proc')/str(state.pid)/'cmdline').read_bytes()
        require(raw == b''.join(os.fsencode(v)+b'\0' for v in plan.command())
                and _pair(**plan.pair_arguments()) == pair and _owns_pair(expected.pid,pair)
                and identity() == expected and selected == read_installer(),
                'foo_holder_changed')
    return expected


def bind_commissioned_exclusion(*, plan, receipt, binding, intent, manifest_sha256,
                                original_sha256, operation_directory, participant_coverage,
                                recovery_group_stop_sha256=None, recovery_group_start_sha256=None,
                                recovery_group_terminal_sha256=None, recovery_native_start_sha256=None,
                                recovery_native_identity=None, read_recovery_native_identity=None):
    """Consume the already observed handoff in the enrolled installer MainPID."""
    require(type(plan) is BootstrapHolder and type(receipt) is ControlProcessIdentity
            and type(binding) is HeldReadBinding and binding.verify() is True
            and binding.row['schema'] == 'uif.foo-isolated-readers/3'
            and binding.row['isolated_direction'] == 'forward'
            and binding.units[2] == plan.bootstrap_unit and plan.unit not in binding.units
            and binding.row['delivery_installer_unit'] == plan.installer_unit
            and plan.operation_sha256 == intent.operation_sha256 == binding.row['operation_sha256']
            and plan.installation_sha256 == intent.installation_sha256 == binding.row['installation_sha256'],
            'foo_holder_scope')
    installer = bind_control_systemd_identity(plan.bootstrap_unit)
    current = installer()
    def handoff():
        if recovery_group_stop_sha256 is None:
            require(all(value is None for value in (recovery_group_start_sha256,recovery_group_terminal_sha256,
                                                     recovery_native_start_sha256,recovery_native_identity,
                                                     read_recovery_native_identity)), 'foo_holder_repair')
            return observe_holder(plan)

        def parked_installer():
            group = protected_record(operation_directory / 'service-group-stop-forward.json')
            switch = protected_record(operation_directory / 'held-switch-forward.json')
            entry = protected_record(operation_directory / 'held-apply.json')
            require(digest(group) == pinned_sha(recovery_group_stop_sha256)
                    and group['operation_sha256'] == switch['operation_sha256'] == intent.operation_sha256
                    and group['switch_intent_sha256'] == digest(switch)
                    and switch['original_sha256'] == original_sha256
                    and switch['stop_entry_sha256'] == digest(entry)
                    and binding.barrier.sealed(intent, manifest_sha256)
                    and not binding.barrier.successor_entered()
                    and (not os.path.lexists(operation_directory / 'service-group-start-forward.json')
                         if recovery_group_start_sha256 is None else
                         digest(protected_record(operation_directory / 'service-group-start-forward.json')) == pinned_sha(recovery_group_start_sha256))
                    and participant_coverage(intent, manifest_sha256, entry) is True,
                    'foo_holder_placed')
            if recovery_group_terminal_sha256 is not None or recovery_native_start_sha256 is not None:
                terminal = protected_record(operation_directory/'service-group-started-forward.json')
                native = protected_record(operation_directory/'native-start-forward.json')
                require(recovery_group_start_sha256 is not None and type(recovery_group_terminal_sha256) is str and type(recovery_native_start_sha256) is str
                        and type(recovery_native_identity) is ControlProcessIdentity
                        and callable(read_recovery_native_identity)
                        and digest(terminal) == pinned_sha(recovery_group_terminal_sha256)
                        and digest(native) == pinned_sha(recovery_native_start_sha256)
                        and not os.path.lexists(operation_directory/'native-started-forward.json')
                        and native.get('operation_sha256') == intent.operation_sha256
                        and read_recovery_native_identity() == recovery_native_identity
                        and native.get('previous_invocation') == entry.get('predecessor_invocation'),
                        'foo_holder_recovery_native')
            else:
                require(recovery_native_identity is None and read_recovery_native_identity is None
                        and not os.path.lexists(operation_directory/'native-start-forward.json')
                        and not os.path.lexists(operation_directory/'native-started-forward.json'),
                        'foo_holder_recovery_native')
            saved = group['states']['installer'][0]
            state = _read_unit(plan.installer_unit)
            if recovery_group_start_sha256 is not None:
                require(saved['unit'] == plan.installer_unit == state.unit
                        and state.active == 'active' and state.sub == 'running'
                        and state.invocation and state.invocation != saved['invocation']
                        and state.pid > 0 and state.pid in state.processes
                        and state.job in ('','0'), 'foo_holder_repair')
                return state
            require(saved['unit'] == plan.installer_unit == state.unit
                    and saved['active'] == 'active' and saved['pid'] > 0
                    and state.invocation in ('', saved['invocation']) and not state.pid
                    and not state.processes and state.job in ('','0')
                    and (state.active, state.sub) == ('inactive','dead'),
                    'foo_holder_parked')
            return state

        return _observe(plan, parked_installer)

    require(current.pid == os.getpid() and receipt == handoff(), 'foo_holder_handoff')
    options = plan.pair_arguments()
    del options['installation_sha256']

    def covered(*args):
        _policy(plan.unit)
        return (installer() == current and binding.verify() is True
                and participant_coverage(*args) is True and installer() == current)

    require(callable(participant_coverage), 'foo_holder_coverage')
    ports = bind_foo_bootstrap_exclusion(intent=intent, manifest_sha256=manifest_sha256,
        original_sha256=original_sha256, operation_directory=operation_directory,
        holder_unit=plan.unit, holder_identity=receipt, barrier=binding.barrier,
        participant_coverage=covered, **options)
    require(installer() == current and receipt == handoff(), 'foo_holder_handoff')
    return ports
