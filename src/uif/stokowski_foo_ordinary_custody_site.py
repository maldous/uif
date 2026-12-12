"""Connect the enrolled namespace observer to the normal root custody receiver."""
from contextlib import contextmanager
from dataclasses import dataclass
import os
from pathlib import Path
import re

from .effect_authority import pinned_sha
from .handoff_store import Hold, require
from .stokowski_foo_admission_publication_transport import (
    ControlProcessIdentity, bind_control_systemd_identity,
)
from .stokowski_foo_enrolled_workspace_freeze import (
    EnrolledWriterWorkspace, WorkspaceFreezeReadback, bind_foo_enrolled_workspace_freeze,
)
from .stokowski_foo_normal_git_custody import build_ordinary_git_custody_receiver
from .stokowski_github_publisher_runtime import RepositoryMetadataReceipt


@dataclass(frozen=True)
class EnrolledStockWriter:
    author_original_sha256: str
    unit: str
    uid: int
    build_sha256: str
    workspace_root: Path


def bind_ordinary_custody_site(*, native_endpoint, native_uid, native_gid, release_sha256,
        observe_native_process, read_enrolled_writer, namespace_site, journal_root,
        read_repository_receipt, clock, observe_mount_namespace=None,
        writer_identity_for=bind_control_systemd_identity, read_publisher_isolation=None,
        retain_repository_receipt=None, resolve_writer_proof=None):
    """The socket selects an original, which selects the enrolled writer.

    Only the protected repository reader can attest the publisher's Git and
    authentication custody. A read-only workspace mount alone cannot do so.
    """
    require(type(native_uid) is int and native_uid > 0
            and native_endpoint.uid == native_uid
            and type(native_gid) is int and native_gid > 0
            and all(callable(x) for x in (read_enrolled_writer, observe_native_process,
                         read_repository_receipt, writer_identity_for, clock))
            and (read_publisher_isolation is None or callable(read_publisher_isolation))
            and (retain_repository_receipt is None
                 or read_publisher_isolation is not None and callable(retain_repository_receipt))
            and (resolve_writer_proof is None or callable(resolve_writer_proof)),
            "foo_ordinary_custody_binding")
    require(isinstance(namespace_site.Refused, type) and issubclass(namespace_site.Refused, ValueError),
            "foo_ordinary_custody_namespace_port")
    native_mount = observe_mount_namespace or (
        lambda pid: Path(f"/proc/{pid}/ns/mnt").stat().st_ino)

    def native_process():
        selected = observe_native_process()
        require(type(selected) is ControlProcessIdentity, "foo_ordinary_custody_native")
        return selected

    def writer_binding(original):
        if original.writer_proof is not None and resolve_writer_proof is not None:
            return resolve_writer_proof(original)
        return read_enrolled_writer(original.author_original_sha256)

    @contextmanager
    def selected(original, *, quiet):
        binding = writer_binding(original)
        require(type(binding) is EnrolledStockWriter
                and pinned_sha(binding.author_original_sha256) == original.author_original_sha256
                and type(binding.unit) is str and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.@-]*[.]service", binding.unit)
                and type(binding.uid) is int and binding.uid > 0
                and isinstance(binding.workspace_root, Path) and binding.workspace_root.is_absolute()
                and original.workspace.parent == binding.workspace_root,
                "foo_ordinary_custody_writer_binding")
        observe_writer = writer_identity_for(binding.unit)
        writer, native = observe_writer(), native_process()
        require(type(writer) is ControlProcessIdentity, "foo_ordinary_custody_writer_identity")
        publisher_namespace = native_mount(native.pid)
        try:
            view = namespace_site.observe_enrolled_writer(original.workspace, require_quiet=quiet,
                writer_unit=binding.unit, writer_uid=binding.uid, writer_build=pinned_sha(binding.build_sha256),
                workspace_root=binding.workspace_root, native_pid=native.pid)
        except namespace_site.Refused as exc:
            raise Hold("foo_ordinary_custody_namespace_refused") from exc
        try:
            def assert_current():
                require(observe_writer() == writer and native_process() == native
                        and native_mount(native.pid) == publisher_namespace
                        and writer_binding(original) == binding,
                        "foo_ordinary_custody_incarnation_changed")

            require(view.pid == writer.pid
                    and (view.workspace_device, view.workspace_inode) == original.workspace_directory
                    and view.namespace != publisher_namespace, "foo_ordinary_custody_workspace_changed")
            assert_current()
            facts = EnrolledWriterWorkspace(original.author_original_sha256, original.workspace,
                original.workspace_directory, writer.invocation, view.namespace, publisher_namespace, True, quiet)
            yield facts, view, native, assert_current, binding, writer, observe_writer
            assert_current()
        finally:
            try:
                os.close(view.target_fd)
            finally:
                os.close(view.namespace_fd)

    def mount_pair(original, view, native):
        path = str(original.workspace)
        writer = namespace_site.nearest(namespace_site.mounts(view.pid), path)
        publisher = namespace_site.nearest(namespace_site.mounts(native.pid), path)
        require(writer["id"] == view.ancestor_mount and "rw" in publisher["options"],
                "foo_ordinary_custody_mount_changed")
        return writer

    async def observe_writer(original):
        with selected(original, quiet=False) as (facts, view, native, _, *_):
            writer_mount = mount_pair(original, view, native)
            if writer_mount["target"] == str(original.workspace):
                # A retained transfer only needs readback, not a fresh freeze.
                return facts
        with selected(original, quiet=True) as (facts, *_):
            return facts

    async def freeze_writer(original, expected):
        with selected(original, quiet=True) as (facts, view, native, assert_current, *_):
            before = mount_pair(original, view, native)
            require(facts == expected and before["target"] != str(original.workspace),
                    "foo_ordinary_custody_freeze_original")
            assert_current()
            require(mount_pair(original, view, native) == before,
                    "foo_ordinary_custody_mount_changed")
            try:
                result = namespace_site.freeze_handles(view.namespace_fd, view.target_fd,
                                                      original.workspace_directory)
            except namespace_site.Refused as exc:
                raise Hold("foo_ordinary_custody_kernel_uncertain") from exc
            path = str(original.workspace)
            writer = namespace_site.nearest(namespace_site.mounts(view.pid), path)
            publisher = namespace_site.nearest(namespace_site.mounts(native.pid), path)
            require(result["readonly"] is True and writer["target"] == path and "ro" in writer["options"]
                    and "rw" in publisher["options"] and result["mount_id"] == writer["id"]
                    and (result["device"], result["inode"]) == original.workspace_directory,
                    "foo_ordinary_custody_freeze_readback")

    async def read_barrier(original, expected):
        with selected(original, quiet=False) as (facts, view, native, assert_current, binding, selected_writer, read_writer):
            require(facts.writer_invocation == expected.writer_invocation
                    and facts.writer_namespace == expected.writer_namespace
                    and facts.publisher_namespace == expected.publisher_namespace,
                    "foo_ordinary_custody_barrier_incarnation")
            writer = mount_pair(original, view, native)
            if writer["target"] != str(original.workspace):
                return None
            require("ro" in writer["options"], "foo_ordinary_custody_barrier_not_readonly")
            if read_publisher_isolation is not None:
                from .stokowski_foo_publisher_isolation import PublisherIsolationReadback
                isolation = read_publisher_isolation(writer=selected_writer, writer_uid=binding.uid,
                                                     observe_writer=read_writer)
                require(type(isolation) is PublisherIsolationReadback
                        and (isolation.writer_namespace, isolation.publisher_namespace)
                            == (facts.writer_namespace, facts.publisher_namespace),
                        "foo_ordinary_custody_publisher_isolation")
            if retain_repository_receipt is not None:
                def assert_frozen():
                    assert_current()
                    require(mount_pair(original, view, native) == writer,
                            "foo_ordinary_custody_mount_changed")
                expected_receipt = retain_repository_receipt(original, native, writer=selected_writer,
                    isolation=isolation, assert_current=assert_frozen)
            receipt = await read_repository_receipt(original, native)
            require(retain_repository_receipt is None or receipt == expected_receipt,
                    "foo_ordinary_custody_repository_receipt_changed")
            require(type(receipt) is RepositoryMetadataReceipt
                    and receipt.publisher_uid == native_uid and receipt.workspace == original.workspace,
                    "foo_ordinary_custody_publisher_receipt")
            assert_current()
            require(mount_pair(original, view, native) == writer, "foo_ordinary_custody_mount_changed")
            return WorkspaceFreezeReadback(facts, True, True, writer["id"], receipt)

    observe, freeze = bind_foo_enrolled_workspace_freeze(journal_root=journal_root,
        observe_writer=observe_writer, freeze_existing_writer=freeze_writer, read_barrier=read_barrier)
    return build_ordinary_git_custody_receiver(native_uid=native_uid, native_endpoint=native_endpoint,
        release_sha256=release_sha256, native_pid=lambda: native_process().pid,
        observe_native_process=native_process, observe_transfer=observe, freeze_original=freeze, clock=clock)


def bind_retained_writer_enrollment(*, enrollment_root):
    """Read only the enrolled writer for an authenticated Author original."""
    from .stokowski_cloudflare.remote_authority import protected_record

    require(isinstance(enrollment_root, Path) and enrollment_root.is_absolute()
            and ".." not in enrollment_root.parts, "foo_ordinary_custody_enrollment")

    def read(author_pin):
        pinned_sha(author_pin)
        row = protected_record(enrollment_root / ("writer-" + author_pin + ".json"))
        require(type(row) is dict and set(row) == {"schema", "author_original_sha256",
                "unit", "uid", "build_sha256", "workspace_root"}
                and row["schema"] == "uif.foo-ordinary-writer-enrollment/1"
                and row["author_original_sha256"] == author_pin
                and type(row["workspace_root"]) is str,
                "foo_ordinary_custody_enrollment_record")
        return EnrolledStockWriter(author_pin, row["unit"], row["uid"],
                                   pinned_sha(row["build_sha256"]), Path(row["workspace_root"]))

    return read


async def run_ordinary_custody_site(*, custody_endpoint, **site):
    """Start only on the inherited, systemd-owned custody socket."""
    from .stokowski_foo_normal_git_custody_ingress import run_normal_git_custody

    receive = bind_ordinary_custody_site(**site)
    await run_normal_git_custody(endpoint=custody_endpoint, native_gid=site["native_gid"],
                                receive=receive)
