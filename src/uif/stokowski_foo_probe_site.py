"""Enrolled read-only Native status and independent probe service composition."""
from dataclasses import asdict, replace
import os
from pathlib import Path
import socket
import stat

from .effect_authority import AuthorityIdentity, pinned_sha
from .handoff_store import decode, digest, require, wire
from .service_identity_readback import IdentityReadbackExpectation
from .stokowski_cloudflare.ordinary_owner_transport import _read_deadline
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_admission_publication_transport import bind_control_systemd_identity
from .stokowski_foo_independent_health import ListenerReadback
from .stokowski_foo_install_notice import _peer

_STATUS = "uif.foo-probe-native-status/1"
_FIELDS = ("authority_id", "session_id", "policy_sha256", "deployment_sha256", "role",
           "coordinator_epoch", "installation_sha256", "commissioned_sha256", "stopped", "lease_seconds")


def bind_probe_status(*, config, native_unit, probe_unit, remote=None):
    """Only Native uses RemoteAuthority. Expose the pinned status projection."""
    require(native_unit != probe_unit, "probe_status_roles")
    native = bind_control_systemd_identity(native_unit)
    probe = bind_control_systemd_identity(probe_unit)
    endpoint = config.native_workspace_endpoint
    require(endpoint.uid > 0, "probe_status_native")
    request = wire(dict(schema=_STATUS, installation_sha256=pinned_sha(config.installation_sha256)))

    def ingress(conn, raw, record):
        if type(record) is not dict or record.get("schema") != _STATUS:
            return False
        with conn:
            pid = native()
            require(raw == request and pid.pid == os.getpid() and os.getresuid() == (endpoint.uid,)*3,
                    "probe_status_native")
            caller = _peer(conn, 0, probe)
            result = remote.status()
            require(set(_FIELDS) <= result.keys() and result["role"] == "native"
                    and result["installation_sha256"] == result["commissioned_sha256"] == config.installation_sha256
                    and native() == pid and _peer(conn, 0, probe) == caller, "probe_status_changed")
            conn.settimeout(4)
            conn.sendall(wire(dict(schema=_STATUS, native=asdict(pid), status={k:result[k] for k in _FIELDS})))
        return True

    def status():
        caller = probe()
        require(os.getresuid() == (0,)*3 and os.getpid() == caller.pid, "probe_status_caller")
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(4)
            conn.connect(str(endpoint.path))
            pid = _peer(conn, endpoint.uid, native)
            conn.sendall(request)
            conn.shutdown(socket.SHUT_WR)
            raw = _read_deadline(conn, 4, limit=4096)
            row = decode(raw, limit=4096)
            require(type(row) is dict and set(row) == {"schema","native","status"}
                    and row["schema"] == _STATUS and row["native"] == asdict(pid)
                    and type(row["status"]) is dict and set(row["status"]) == set(_FIELDS)
                    and wire(row) == raw and _peer(conn, endpoint.uid, native) == pid and probe() == caller,
                    "probe_status_response")
            return row["status"]

    return ingress if remote is not None else status


def native_listener(endpoint, unit):
    """Correlate the protected socket node, kernel listener and service FD."""
    native = bind_control_systemd_identity(unit)

    def observe(name):
        path = endpoint.path
        require(name == str(path) and path.resolve(strict=True) == path, "probe_listener_path")
        pid = native()
        node = path.lstat()
        require(stat.S_ISSOCK(node.st_mode) and node.st_uid == endpoint.uid
                and not node.st_mode & 0o002, "probe_listener_node")
        def inodes():
            rows = [line.split(maxsplit=7) for line in Path('/proc/net/unix').read_text(encoding='utf-8', errors='surrogateescape').splitlines()[1:]]
            return [r[6] for r in rows if len(r)==8 and r[7]==name
                    and r[3:6] == ['00010000', '0001', '01']]
        chosen = inodes()
        require(len(chosen) == 1, "probe_listener_ambiguous")
        for fd in Path('/proc', str(pid.pid), 'fd').iterdir():
            try:
                if os.readlink(fd) == 'socket:[' + chosen[0] + ']':
                    break
            except FileNotFoundError:
                continue
        else:
            raise ValueError('probe_listener_owner')
        require(path.lstat() == node and inodes() == chosen and native() == pid, "probe_listener_changed")
        return ListenerReadback(name, node.st_uid, pid, node.st_dev, node.st_ino)

    return observe


def _held_destination(binding, ordinary):
    """Only the isolated reader uses the commissioned startup selection.

    The delivery marker belongs to a completed publication and can be absent
    before the first one. Never redirect the ordinary publication observer.
    """
    selected = binding.destination
    if binding.row['schema'] not in ('uif.foo-isolated-readers/2', 'uif.foo-isolated-readers/3'):
        return selected == ordinary
    require(selected.selection_path != ordinary.selection_path
            and selected == replace(ordinary, selection_path=selected.selection_path),
            'foo_held_probe_destination')
    record = protected_record(selected.selection_path)
    require(digest(record) == binding.row['selection_sha256']
            and record.get('schema') == 'uif.stokowski-commissioned-normal/1'
            and record.get('mode') == 'normal' and record.get('unit') == selected.unit
            and record.get('release_sha256') == binding.row['release_sha256']
            and record.get('stage') == str(selected.entry_path.parent)
            and selected.entry_path.name == 'launch.py', 'foo_held_probe_selection')
    pinned_sha(record.get('launcher_sha256'))
    return True


def bind_probe_site(profile_path, profile_sha256, enrollment_path, *, held_binding=None, successor_writer=None):
    """Bind the protected probe profile to authenticated readers, without a trigger."""
    from .stokowski_foo_effect_feed import read_stream_profile
    from .stokowski_foo_normal_owner_configuration import read_foo_normal_owner_configuration
    from .stokowski_foo_independent_observers import bind_foo_accounted_read_trace
    from .stokowski_foo_independent_probe_owner import (
        bind_protected_probe_original_reader, ProbeOriginalLocator, _separate_roots,
    )
    from .stokowski_foo_independent_probe_service import (
        _ACTIVE, _trigger_enrollment, _path, ProbeServiceCallbacks, FooSelectedDestination,
    )

    profile = protected_record(profile_path)
    require(digest(profile) == pinned_sha(profile_sha256)
            and profile["schema"] == "uif.foo-independent-probe-site/1", "probe_site_profile")
    registration = protected_record(enrollment_path)
    pin = pinned_sha(profile["callback_enrollment_sha256"])
    require(type(registration) is dict and digest(registration) == pin
            and set(registration) == {"schema", "owner", "owner_sha256", "preparation_root",
                "identity", "epoch", "accounting", "accounting_sha256", "fence_root", "fence_device", "fence_inode"}
            and registration["schema"] == "uif.foo-independent-probe-readers/1", "probe_site_readers")
    config = read_foo_normal_owner_configuration(_path(registration["owner"]),
                                                  pinned_sha(registration["owner_sha256"]))
    destination = FooSelectedDestination(**{k:_path(v) if k.endswith(("_path","_root")) else v
                                          for k,v in profile["destination"].items()})
    active = config.native_workspace_endpoint
    trigger = _trigger_enrollment(profile)
    require(trigger is not None and profile["listeners"] == [[str(active.path), active.uid]]
            and type(registration["epoch"]) is int and registration["epoch"] > 0,
            "probe_site_listener")
    authority = IdentityReadbackExpectation("native", AuthorityIdentity(**registration["identity"]),
        registration["epoch"], config.installation_sha256, False)
    stream = read_stream_profile(profile["effect_stream"])
    accounting_path = _path(registration["accounting"])
    account = protected_record(accounting_path)
    require(stream["native"] == {"unit":destination.unit, "uid":active.uid}
            and stream["probe"] == {"unit":profile["owner_unit"], "uid":0}
            and stream["accounting"] == {"unit":account["unit"], "uid":account["uid"]}
            and trigger["installer_unit"] not in (account["unit"], stream["feed"]["unit"]),
            "probe_site_measurement")
    trace = bind_foo_accounted_read_trace(enrollment_path=accounting_path,
        enrollment_sha256=registration["accounting_sha256"], destination=destination)
    from .stokowski_foo_publish_fence import PublishFence
    fence = PublishFence(_path(registration["fence_root"]), config.installation_sha256,
                         registration["fence_device"], registration["fence_inode"])
    root = _path(registration["preparation_root"])
    _separate_roots(root, fence.directory, *(_path(profile[key]) for key in
                    ("install_root", "receipt_root", "health_root", "journal_root", "input_root")))
    read = bind_protected_probe_original_reader(input_root=_path(profile["input_root"]),
        publisher_enrollment_sha256=profile["publisher_enrollment_sha256"])
    status = bind_probe_status(config=config, native_unit=destination.unit, probe_unit=profile["owner_unit"])

    def original():
        locator = _ACTIVE.get()
        require(type(locator) is ProbeOriginalLocator and protected_record(profile_path) == profile
                and protected_record(enrollment_path) == registration and _trigger_enrollment(profile) == trigger,
                "probe_site_current")
        proof = read(locator)
        require(proof.installation_sha256 == config.installation_sha256, "probe_site_installation")
        return locator, proof

    def attest(expected, operation=None):
        from .stokowski_foo_install_attestation import bind_foo_install_attestation
        locator, proof = original()
        require(expected == proof and (operation is None or operation == locator.operation),
                "probe_site_formation")
        return bind_foo_install_attestation(config=config, proof=proof, operation=locator.operation,
            native_unit=destination.unit, caller_unit=profile["owner_unit"], role="probe")

    def installed(expected):
        from .stokowski_foo_install_source import bind_observed_install_source
        locator, proof = original()
        require(expected == destination and proof.candidate.binding.repo == destination.repository,
                "probe_site_destination")
        observer = bind_observed_install_source(destination=destination, preparation_root=root,
            install_root=_path(profile["install_root"]), install_enrollment_sha256=profile["install_enrollment_sha256"],
            installer_unit=trigger["installer_unit"], locator=locator,
            verify_sealed_claim=lambda intent: fence.frozen(intent, proof)
                and attest(proof).claim(proof) == proof.claim)
        return observer(destination)

    require((held_binding is None) == (config.writer_barrier is None), 'foo_held_probe_barrier')
    require(successor_writer is None or held_binding is not None, 'foo_held_probe_successor')
    held_read = None
    held_reader_unit = None
    if held_binding is not None:
        from .stokowski_foo_held_transport import HeldReadBinding, bind_held_probe_read
        require(type(held_binding) is HeldReadBinding and _held_destination(held_binding, destination)
                and held_binding.barrier == config.writer_barrier
                and held_binding.row['installation_sha256'] == config.installation_sha256
                and held_binding.matches_delivery(destination.unit, profile['owner_unit'],
                    trigger['installer_unit'], config.control_unit)
                and held_binding.uids[0] == active.uid
                and held_binding.endpoints == (active.path, _path(profile['socket']))
                and held_binding.accounting == accounting_path
                and held_binding.row['accounting_sha256'] == registration['accounting_sha256'],
                'foo_held_probe_roles')
        held_reader_unit = held_binding.units[2]
        # v3's delivery installer is only the publication trigger; its held
        # reader must be the separately enrolled bootstrap owner.  Legacy
        # enrollments retain their one-installer identity.
        require((held_binding.row['schema'] == 'uif.foo-isolated-readers/3'
                 and held_reader_unit != trigger['installer_unit'])
                or (held_binding.row['schema'] != 'uif.foo-isolated-readers/3'
                    and held_reader_unit == trigger['installer_unit']),
                'foo_held_probe_reader')
        from .stokowski_foo_writer_barrier import selected_owner_release
        require(selected_owner_release(held_binding, config) == held_binding.row['release_sha256'],
                'foo_held_selected_release')
        if successor_writer is not None:
            from .stokowski_foo_writer_barrier import DeferredSuccessor
            require(type(successor_writer) is DeferredSuccessor, 'foo_held_probe_successor')
            successor_writer.check_scope(held_binding, config)
        held_read = bind_held_probe_read(held_binding)
    return ProbeServiceCallbacks(pin, authority, status, installed, native_listener(active, destination.unit),
        trace, lambda proof, op: attest(proof, op).canonical(proof, op),
        lambda proof: attest(proof).claim(proof), held_read=held_read,
        held_reader_unit=held_reader_unit,
        writer_barrier=successor_writer or (held_binding.barrier if held_binding is not None else None))
