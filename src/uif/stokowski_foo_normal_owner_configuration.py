"""Select a single protected normal-site configuration for Foo's owner roles."""
import asyncio
import os
import signal
import socket
from dataclasses import dataclass, fields
from pathlib import Path

from .effect_authority import pinned_sha
from .stokowski_foo_writer_barrier import WriterBarrier, enroll_writer
from .handoff_store import digest, require
from .stokowski_cloudflare.ordinary_foo_control_site import FooControlMaterial
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from .stokowski_cloudflare.ordinary_native_evidence_transport import bind_native_publisher_source_client
from .stokowski_cloudflare.ordinary_role_assembly import EnrolledAssembly
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_admission_publisher_inbox import bind_foo_publisher_notify
from .stokowski_foo_admission_publisher_service import (
    bind_foo_admission_publisher_service, serve_foo_admission_publisher,
)
from .stokowski_foo_normal_control_admission import mount_foo_normal_control_admission
from .stokowski_foo_normal_control_completion import mount_foo_normal_control_completion
from .stokowski_foo_normal_owner_package import bind_foo_normal_control_package
from .stokowski_foo_writable_owner_site import bind_foo_writable_site_policy
from .stokowski_foo_writable_policy import (
    WritableIssuePolicyDirectories, bind_foo_control_initial_plan_publisher,
    bind_foo_control_initial_plan_source,
)


@dataclass(frozen=True)
class FooNormalOwnerConfiguration:
    installation_sha256: str
    release_sha256: str
    workspace_root: Path
    plan_heads: Path
    plan_records: Path
    stage_policies: Path
    admission_leaves: Path
    publisher_journal: Path
    publisher_endpoint: OwnerEndpoint
    control_endpoint: OwnerEndpoint
    native_workspace_endpoint: OwnerEndpoint
    control_unit: str
    writer_barrier: WriterBarrier | None = None
    # release_sha256 remains the original owner protocol binding. Only v3
    # separates the physical selection from the existing authority grant.
    physical_release_sha256: str | None = None

    def __post_init__(self):
        pinned_sha(self.installation_sha256)
        pinned_sha(self.release_sha256)
        if self.physical_release_sha256 is not None:
            require(self.writer_barrier is not None
                    and pinned_sha(self.physical_release_sha256) != self.release_sha256,
                    'foo_normal_physical_release')
        roots = (self.workspace_root, self.plan_heads, self.plan_records,
                 self.stage_policies, self.admission_leaves, self.publisher_journal)
        if self.writer_barrier is not None:
            require(type(self.writer_barrier) is WriterBarrier
                    and self.writer_barrier.installation_sha256 == self.installation_sha256,
                    'foo_normal_writer_installation')
            roots += (self.writer_barrier.directory,)
        require(all(isinstance(root, Path) and root.is_absolute()
                    and root != Path("/") and ".." not in root.parts for root in roots),
                "foo_normal_owner_configuration_roots")
        require(all(not left.is_relative_to(right) and not right.is_relative_to(left)
                    for index, left in enumerate(roots) for right in roots[index+1:]),
                "foo_normal_owner_configuration_overlapping_roots")
        endpoints = (self.publisher_endpoint, self.control_endpoint, self.native_workspace_endpoint)
        require(all(type(ep) is OwnerEndpoint for ep in endpoints)
                and len({ep.path for ep in endpoints}) == len({ep.uid for ep in endpoints}) == 3
                and self.publisher_endpoint.uid == 0 and type(self.control_unit) is str
                and self.control_unit.endswith(".service"), "foo_normal_owner_configuration_endpoints")


def read_foo_normal_owner_configuration(path, expected_sha256):
    record = protected_record(path)
    names = {"schema", *(f.name for f in fields(FooNormalOwnerConfiguration))}
    require(type(record) is dict and (
            record.get("schema") == "uif.foo-normal-owner-configuration/1"
            and set(record) == names - {"writer_barrier", "physical_release_sha256"}
            or record.get("schema") == "uif.foo-normal-owner-configuration/2" and set(record) == names - {"physical_release_sha256"}
            or record.get("schema") == "uif.foo-normal-owner-configuration/3"
            and set(record) == names and type(record["physical_release_sha256"]) is str)
            and digest(record) == pinned_sha(expected_sha256), "foo_normal_owner_configuration_pin")
    values = dict(record)
    del values["schema"]
    if "writer_barrier" in values:
        gate = values["writer_barrier"]
        require(type(gate) is dict and set(gate) == {"directory","device","inode","operation_sha256"}
                and type(gate["directory"]) is str and str(Path(gate["directory"])) == gate["directory"],
                "foo_normal_writer_binding")
        values["writer_barrier"] = WriterBarrier(Path(gate["directory"]), gate["device"],
            gate["inode"], record["installation_sha256"], gate["operation_sha256"])
    for name in ("workspace_root", "plan_heads", "plan_records", "stage_policies",
                 "admission_leaves", "publisher_journal"):
        require(type(values[name]) is str, "foo_normal_owner_configuration_path")
        values[name] = Path(values[name])
    for name in ("publisher_endpoint", "control_endpoint", "native_workspace_endpoint"):
        value = values[name]
        require(type(value) is dict and set(value) == {"path", "uid"} and type(value["path"]) is str,
                "foo_normal_owner_configuration_endpoint")
        values[name] = OwnerEndpoint(Path(value["path"]), value["uid"])
    return FooNormalOwnerConfiguration(**values)


def enroll_configured_writer(config, successor=None):
    """Only the reviewed process wrapper may supply the scoped successor ports."""
    if successor is None:
        if config.writer_barrier is not None:
            enroll_writer(config.writer_barrier)
        return
    from .stokowski_foo_held_transport import HeldReadBinding
    from .stokowski_foo_writer_barrier import DeferredSuccessor
    require(type(successor) is tuple and len(successor) == 2
            and type(successor[0]) is HeldReadBinding
            and (successor[1] is None or type(successor[1]) is DeferredSuccessor),
            'foo_configured_writer_ports')
    binding, deferred = successor
    if deferred is None:
        from .stokowski_foo_writer_barrier import selected_owner_release
        require(binding.row.get('isolated_direction') == 'rollback'
                and binding.barrier == config.writer_barrier
                and binding.row['installation_sha256'] == config.installation_sha256
                and binding.row['release_sha256'] == selected_owner_release(binding, config),
                'foo_configured_inverse_writer')
    else:
        deferred.check_scope(binding, config)
    enroll_writer(config.writer_barrier, deferred=deferred)


def _site(config, observe_source):
    require(type(config) is FooNormalOwnerConfiguration, "foo_normal_owner_configuration")
    return bind_foo_writable_site_policy(policy_path=None, policy_sha256=None,
        installation_sha256=config.installation_sha256, workspace_root=config.workspace_root,
        observe_source=observe_source, issue_policies=WritableIssuePolicyDirectories(
            config.plan_heads, config.plan_records))


def build_foo_configured_normal_control(*, config, assembly, material, binding, observe_issue, observe_source,
        resolve_delivery_policy_pin, observe_candidate, clock, read_retained_plan, pin_retained_plan,
        observe_retained_source, read_terminal=None, publication_only=False, successor=None):
    require(type(config) is FooNormalOwnerConfiguration and type(assembly) is EnrolledAssembly
            and type(material) is FooControlMaterial and assembly.role == "control"
            and assembly.uid == material.control_uid == config.control_endpoint.uid
            and assembly.installation_sha256 == material.installation_sha256 == config.installation_sha256
            and assembly.release_sha256 == material.release_binding_sha256 == config.release_sha256
            and dict(assembly.endpoints).get("completion") == config.control_endpoint
            and material.native_workspace_endpoint == config.native_workspace_endpoint
            and material.workspace_roots.get("UIF") == config.workspace_root,
            "foo_normal_control_configuration_selection")
    enroll_configured_writer(config, successor)
    site = _site(config, observe_source)
    control = bind_foo_normal_control_package(site=site, material=material, observe_issue=observe_issue,
        normal_context={"delivery_policy_root": config.stage_policies,
                        "resolve_delivery_policy_pin": resolve_delivery_policy_pin,
                        "admission_root": config.admission_leaves,
                        "native_uid": config.native_workspace_endpoint.uid,
                        "observe_candidate": observe_candidate, "clock": clock,
                        "read_retained_plan": read_retained_plan, "pin_retained_plan": pin_retained_plan,
                        "observe_retained_source": observe_retained_source})
    require(type(publication_only) is bool and (not publication_only or callable(read_terminal)),
            "foo_normal_control_completion_mode")
    terminal = None
    if read_terminal is not None:
        from .stokowski_control_normal_terminal import (
            bind_normal_publication_completion, bind_normal_terminal_completion,
        )
        bind = bind_normal_publication_completion if publication_only else bind_normal_terminal_completion
        source = {'read_publication' if publication_only else 'read_terminal': read_terminal}
        terminal = bind(read_continuation=control.read_continuation, **source,
            transport=binding.transport, journal_root=material.decision_root,
            control_identity=material.control_identity, installation_sha256=config.installation_sha256,
            control_uid=material.control_uid)
    completion = mount_foo_normal_control_completion(binding=binding, material=material, site=site, control=control,
                                                     attest_terminal=terminal, publication_only=publication_only)
    notify = bind_foo_publisher_notify(publisher_endpoint=config.publisher_endpoint,
        control_uid=config.control_endpoint.uid, release_sha256=config.release_sha256)
    return mount_foo_normal_control_admission(binding=completion, control=control, notify_publisher=notify)


def build_foo_configured_native_workspace(*, config, assembly, observe_source, journal_root,
                                          workspace_roots, ordinary_resolve, evidence_ingress,
                                          root_publisher_evidence=None):
    require(type(config) is FooNormalOwnerConfiguration and type(assembly) is EnrolledAssembly
            and assembly.role == "native" and assembly.uid == config.native_workspace_endpoint.uid
            and assembly.installation_sha256 == config.installation_sha256
            and assembly.release_sha256 == config.release_sha256
            and dict(assembly.endpoints).get("workspace-read") == config.native_workspace_endpoint
            and dict(assembly.peer_uids).get("workspace-read") == config.control_endpoint.uid
            and workspace_roots.get("UIF") == config.workspace_root,
            "foo_normal_native_configuration_selection")
    return _site(config, observe_source)["native"](native_uid=assembly.uid, control_uid=config.control_endpoint.uid,
        release_sha256=config.release_sha256, journal_root=journal_root, workspace_roots=workspace_roots,
        ordinary_resolve=ordinary_resolve, evidence_ingress=evidence_ingress, root_publisher_read=True,
        root_publisher_evidence=root_publisher_evidence)


def build_foo_configured_initial_plan_publisher(*, config, observe_source):
    """Use the same upstream roots as Control; never write Publisher leaves."""
    require(type(config) is FooNormalOwnerConfiguration, "foo_normal_owner_configuration")
    return bind_foo_control_initial_plan_publisher(
        installation_sha256=config.installation_sha256, workspace_root=config.workspace_root,
        observe_source=observe_source, issue_policies=WritableIssuePolicyDirectories(
            config.plan_heads, config.plan_records))


def build_foo_configured_initial_plan_source(*, config, observe_source):
    """Bind the upstream adoption action to the same root pair as Control."""
    require(type(config) is FooNormalOwnerConfiguration, "foo_normal_owner_configuration")
    return bind_foo_control_initial_plan_source(
        installation_sha256=config.installation_sha256, workspace_root=config.workspace_root,
        observe_source=observe_source, issue_policies=WritableIssuePolicyDirectories(
            config.plan_heads, config.plan_records))


def build_foo_configured_admission_publisher(*, config, observe_source):
    return bind_foo_admission_publisher_service(site=_site(config, observe_source),
        publisher_endpoint=config.publisher_endpoint, control_endpoint=config.control_endpoint,
        control_unit=config.control_unit, native_workspace_endpoint=config.native_workspace_endpoint,
        release_sha256=config.release_sha256, journal_root=config.publisher_journal,
        admission_root=config.admission_leaves)

async def run_foo_configured_admission_publisher(*, configuration_path, configuration_sha256,
                                                  observe_source=None, successor=None):
    """Entry point for a protected, socket-activated admission Publisher.

    The owner startup source supplies the enrolled observer. Neither an
    incoming request nor the shared JSON can select a callback.
    """
    require(os.getresuid() == (0, 0, 0)
            and os.environ.get("LISTEN_PID") == str(os.getpid())
            and os.environ.get("LISTEN_FDS") == "1"
            and (observe_source is None or callable(observe_source)), "foo_normal_publisher_activation")
    config = read_foo_normal_owner_configuration(configuration_path, configuration_sha256)
    enroll_configured_writer(config, successor)
    if observe_source is None:
        observe_source = bind_native_publisher_source_client(endpoint=config.native_workspace_endpoint,
                                                            release_sha256=config.release_sha256)
    service = build_foo_configured_admission_publisher(config=config, observe_source=observe_source)
    with socket.socket(fileno=3) as listener:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        registered = []
        try:
            for signum in (signal.SIGTERM, signal.SIGINT):
                loop.add_signal_handler(signum, stop.set)
                registered.append(signum)
            await serve_foo_admission_publisher(service, listener, stop)
        finally:
            for signum in registered:
                loop.remove_signal_handler(signum)
