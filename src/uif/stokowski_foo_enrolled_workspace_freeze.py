"""Durable custody orchestration around the enrolled writer's freeze mechanism.

The enrolled host adapters supply the real process, mount and receipt
observations. This module has no generic mount or command interface.
"""
import asyncio
from dataclasses import dataclass
from pathlib import Path

from .effect_authority import pinned_sha
from .handoff_store import decode, digest, require, wire
from .stokowski_cloudflare.native_composition import (
    _handoff_directory, _retain_handoff_original, _retained_handoff_bytes,
)
from .stokowski_foo_normal_git_custody import NormalGitCustodyOriginal, custody_original_document
from .stokowski_github_publisher_runtime import RepositoryMetadataReceipt


@dataclass(frozen=True)
class EnrolledWriterWorkspace:
    author_original_sha256: str
    workspace: Path
    workspace_directory: tuple[int, int]
    writer_invocation: str
    writer_namespace: int
    publisher_namespace: int
    isolated: bool
    quiescent: bool


@dataclass(frozen=True)
class WorkspaceFreezeReadback:
    writer: EnrolledWriterWorkspace
    writer_read_only: bool
    publisher_writable: bool
    mount_id: int
    receipt: RepositoryMetadataReceipt


def enrolled_writer_record(writer, workspace, directory, author_original_sha256):
    """Check the enrolled writer's identity independently of any freeze action."""
    require(type(writer) is EnrolledWriterWorkspace and writer.isolated is True
            and (writer.workspace, writer.workspace_directory, writer.author_original_sha256)
            == (workspace, directory, author_original_sha256)
            and type(writer.writer_namespace) is int and type(writer.publisher_namespace) is int
            and min(writer.writer_namespace, writer.publisher_namespace) > 0
            and writer.writer_namespace != writer.publisher_namespace
            and type(writer.writer_invocation) is str and bool(writer.writer_invocation),
            "foo_workspace_freeze_writer")
    pinned_sha(writer.author_original_sha256)
    return {"author_original_sha256": writer.author_original_sha256, "workspace": str(writer.workspace),
            "workspace_directory": list(writer.workspace_directory),
            "writer_invocation": writer.writer_invocation, "writer_namespace": writer.writer_namespace,
            "publisher_namespace": writer.publisher_namespace}


def bind_foo_enrolled_workspace_freeze(*, journal_root, observe_writer, freeze_existing_writer, read_barrier):
    """Freeze only the exact current writer, and observe rather than replay an intent."""
    require(isinstance(journal_root, Path) and journal_root.is_absolute()
            and all(callable(callback) for callback in
                    (observe_writer, freeze_existing_writer, read_barrier)),
            "foo_workspace_freeze_binding")
    lock = asyncio.Lock()

    def location(original):
        require(type(original) is NormalGitCustodyOriginal, "foo_workspace_freeze_original")
        return digest(custody_original_document(original)) + ".freeze"

    def read_intent(name):
        try:
            with _handoff_directory(journal_root) as fd:
                return _retained_handoff_bytes(fd, name, 8192)
        except FileNotFoundError:
            return None

    def writer_record(original, writer):
        return enrolled_writer_record(writer, original.workspace, original.workspace_directory,
                                      original.author_original_sha256)

    async def observe(original):
        raw = await asyncio.to_thread(read_intent, location(original))
        if raw is None:
            return None
        writer = await observe_writer(original)
        expected = writer_record(original, writer)
        require(raw == wire({"schema": "uif.foo-ordinary-freeze-intent/1", "writer": expected})
                and decode(raw, limit=8192)["writer"] == expected, "foo_workspace_freeze_original_changed")
        result = await read_barrier(original, writer)
        if result is None:
            return None
        require(type(result) is WorkspaceFreezeReadback and writer_record(original, result.writer) == expected
                and result.writer_read_only is True and result.publisher_writable is True
                and type(result.mount_id) is int and result.mount_id > 0
                and type(result.receipt) is RepositoryMetadataReceipt
                and result.receipt.workspace == original.workspace
                and result.receipt.exclusive_publisher is True
                and result.receipt.author_git_config_read_only is True
                and result.receipt.author_auth_config_read_only is True,
                "foo_workspace_freeze_readback")
        require(writer_record(original, await observe_writer(original)) == expected,
                "foo_workspace_freeze_original_changed")
        return result.receipt

    async def freeze(original):
        async with lock:
            name = location(original)
            if await asyncio.to_thread(read_intent, name) is not None:
                return await observe(original)
            writer = await observe_writer(original)
            bound = writer_record(original, writer)
            require(writer.quiescent is True and await read_barrier(original, writer) is None,
                    "foo_workspace_freeze_not_quiescent")
            require(await observe_writer(original) == writer, "foo_workspace_freeze_writer_changed")
            payload = wire({"schema": "uif.foo-ordinary-freeze-intent/1", "writer": bound})
            saved = await asyncio.to_thread(_retain_handoff_original, journal_root, name, payload, 8192)
            if saved.created:
                await freeze_existing_writer(original, writer)
            return await observe(original)

    return observe, freeze
