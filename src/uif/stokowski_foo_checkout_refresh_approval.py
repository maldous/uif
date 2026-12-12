"""Retain source evidence before authorizing a normal standing-source refresh."""
from asyncio import to_thread
from dataclasses import asdict
from hashlib import sha256
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .effect_authority import SourcePin, pinned_sha
from .handoff_store import digest, require, wire
from .stokowski_cloudflare.native_composition import _rename_private_noreplace
from .stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinarySource
from .stokowski_cloudflare.native_workspace_preparation import verify_pinned_bundle
from .stokowski_cloudflare.ordinary_foo_native_host_binding import _record_name
from .stokowski_cloudflare.ordinary_standing_source import SourceAuthority, parse_standing_source
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_checkout_export import FooCheckoutExport, MAX_BUNDLE_BYTES
from .stokowski_foo_refill import ReleasedPublication


def _retain(root, name, data):
    require(os.geteuid() == 0 and root.resolve(strict=True) == root, "foo_source_record_owner")
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        original = os.fstat(fd)
        require(original.st_uid == 0 and not original.st_mode & 0o022, "foo_source_record_directory")
        temp_name = None
        try:
            with NamedTemporaryFile(dir=root, prefix=".checkout-", delete=False) as temp:
                temp_name = Path(temp.name).name
                temp.write(data)
                temp.flush()
                os.fchmod(temp.fileno(), 0o444)
                os.fsync(temp.fileno())
            current = root.lstat()
            require((current.st_dev, current.st_ino) == (original.st_dev, original.st_ino),
                    "foo_source_record_directory")
            try:
                _rename_private_noreplace(fd, temp_name, name, error="foo_source_record_publish")
            except FileExistsError:
                pass
            os.fsync(fd)
        finally:
            if temp_name is not None:
                try:
                    os.unlink(temp_name, dir_fd=fd)
                except FileNotFoundError:
                    pass
    finally:
        os.close(fd)


def bind_foo_checkout_refresh_approval(*, installation, source_root, approval_root, authority,
                                       read_approval, read_checkout, observe_release, observe_source):
    installation = pinned_sha(installation)
    require(type(authority) is SourceAuthority
            and all(callable(p) for p in (read_approval, read_checkout, observe_release, observe_source)),
            "foo_source_checkout_approval_binding")

    async def prepare(witness):
        require(type(witness) is ReleasedPublication and witness.repository == authority.repository
                and witness.project == "UIF" and witness.verified_merge is not None,
                "foo_source_checkout_release")
        operation = pinned_sha(witness.operation)
        if read_approval(operation) is not None:
            return  # The refresh journal verifies the original and handles lost replies.
        selected = source_root / "UIF.json"
        predecessor = protected_record(selected)
        prior = parse_standing_source(predecessor, "UIF", authority)
        prior_record = protected_record(source_root / _record_name(prior))
        require(SourcePin(**prior_record["source"]) == prior, "foo_source_checkout_predecessor")
        checkout = await read_checkout(witness)
        require(type(checkout) is FooCheckoutExport and type(checkout.source) is SourcePin
                and (checkout.source.repository, checkout.source.branch, checkout.source.head) ==
                    (authority.repository, "develop", checkout.source.base)
                and type(checkout.bundle) is bytes and 0 < len(checkout.bundle) <= MAX_BUNDLE_BYTES
                and sha256(checkout.bundle).hexdigest() == checkout.bundle_sha256,
                "foo_source_checkout_original")
        record_name = _record_name(checkout.source)
        path = source_root / record_name
        try:
            row = protected_record(path)
        except FileNotFoundError:
            # Content-addressed bundle permits a prior incomplete export to
            # remain inert even if Git repacks the same commit differently.
            bundle = source_root / (checkout.bundle_sha256 + ".bundle")
            _retain(source_root, bundle.name, checkout.bundle)
            verify_pinned_bundle(bundle, checkout.bundle_sha256)
            row = {"source": asdict(checkout.source), "current_develop": checkout.source.base,
                   "bundle": str(bundle), "bundle_sha256": checkout.bundle_sha256,
                   "project_root": prior_record["project_root"]}
            _retain(source_root, record_name, wire(row))
        require(protected_record(path) == row and SourcePin(**row["source"]) == checkout.source,
                "foo_source_checkout_record_changed")
        # A separate Native read verifies both the protected bundle and the
        # current canonical ref; a successful transfer alone is not proof.
        current = await to_thread(observe_source, checkout.source)
        require(type(current) is CurrentOrdinarySource and current.source == checkout.source and current.current_develop == checkout.source.base
                and current.bundle_sha256 == row["bundle_sha256"]
                and await observe_release(witness.completion_sha256) == witness
                and protected_record(selected) == predecessor, "foo_source_checkout_readback")
        document = {"schema": "uif.foo-approved-source-refresh/1",
                    "installation_sha256": installation, "operation": operation,
                    "release_sha256": pinned_sha(witness.release_sha256),
                    "predecessor_sha256": digest(predecessor), "source": asdict(checkout.source)}
        name = "approved-" + operation + ".json"
        _retain(approval_root, name, wire(document))
        require(protected_record(approval_root / name) == document, "foo_source_checkout_approval_changed")

    return prepare
