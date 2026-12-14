"""Check the enrolled Workers Free listener and pinned workspace inventory."""
from dataclasses import dataclass
from uif.effect_authority import pinned_sha
from uif.handoff_store import require, digest
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from tools.delivery.read_foo_bootstrap_receivers import _channels


@dataclass(frozen=True)
class BootstrapSupportObservation:
    installation_sha256: str
    operation_sha256: str
    workers_originals: int
    linear_originals: int
    supporting_pins: tuple[str,...]

    def __post_init__(self):
        require(type(self.workers_originals) is type(self.linear_originals) is int
                and self.workers_originals == self.linear_originals == 0
                and type(self.supporting_pins) is tuple and len(self.supporting_pins) == 3
                and all(pinned_sha(p) for p in (self.installation_sha256,self.operation_sha256,
                                                 *self.supporting_pins)), 'foo_bootstrap_support_changed')


def bind_foo_bootstrap_support(*, installation_sha256, operation_sha256, worker_unit, worker_socket,
                               worker_identity, worker_original_count, cold_inventory, cold_inventory_pin,
                               verify_scope):
    """Caller verifies installed code, current worker identity and single idle thread."""
    require(all(callable(p) for p in (worker_original_count,cold_inventory,verify_scope))
            and type(worker_identity) is ControlProcessIdentity and type(worker_socket) is str
            and worker_socket.startswith('/') and worker_unit.endswith('.service'),
            'foo_bootstrap_support_binding')
    pin = pinned_sha(cold_inventory_pin)

    def check():
        require(verify_scope()==worker_identity,'foo_bootstrap_support_process')
        channels = _channels({worker_unit:worker_identity},{worker_unit:[worker_socket]})
        return digest([worker_identity.invocation,worker_identity.pid]),channels[worker_unit]

    def sample():
        before = check()
        workers = worker_original_count()
        inventory = cold_inventory()
        require(digest(inventory)==pin and type(inventory['markers']) is dict and inventory['markers'],
                'foo_bootstrap_support_inventory')
        linear = 0
        for rows in inventory['markers'].values():
            if type(rows) is str:
                require(rows in ('no-git-directory','no-marker-directory'),'foo_bootstrap_support_inventory')
                continue
            require(type(rows) in (tuple,list) and rows,'foo_bootstrap_support_inventory')
            linear += sum(row[0]=='file' and row[1].endswith('.linear') for row in rows)
        require(check()==before, 'foo_bootstrap_support_changed')
        return BootstrapSupportObservation(installation_sha256,operation_sha256,workers,linear,(*before,pin))

    def read():
        first = sample()
        require(sample()==first,'foo_bootstrap_support_changed')
        return first
    return read
