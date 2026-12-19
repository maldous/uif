"""Start one enrolled Foo owner using an inherited systemd Unix socket."""
import argparse
import asyncio
from dataclasses import asdict, fields
import hashlib
import importlib.util
import os
from pathlib import Path
import sys
import time

# The installer supplies the immutable root-owned package's import root.
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from uif.handoff_store import digest, require
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_cloudflare.remote_authority import protected_record
from uif.stokowski_foo_admission_publication_transport import bind_control_systemd_identity
from uif.stokowski_foo_normal_owner_configuration import (
    read_foo_normal_owner_configuration, run_foo_configured_admission_publisher,
)
from uif.stokowski_foo_normal_git_custody import custody_original_document
from uif.stokowski_foo_ordinary_custody_site import (
    bind_retained_writer_enrollment, run_ordinary_custody_site,
)
from uif.stokowski_github_publisher_runtime import RepositoryMetadataReceipt, _repository_metadata


def namespace_site(path, pin):
    with path.open("rb") as stream:
        raw = stream.read(131073)
    require(len(raw) <= 131072 and hashlib.sha256(raw).hexdigest() == pin,
            "foo_socket_owner_namespace_site")
    spec = importlib.util.spec_from_file_location("selected_foo_namespace", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    exec(compile(raw, str(path), "exec"), module.__dict__)
    return module


def repository_receipt_reader(config, enrollment):
    required = {"schema", "installation_sha256", "release_sha256", "publisher_uid",
                "publisher_identity_sha256", "receipt_root"}
    require(type(enrollment) is dict and set(enrollment) == required
            and (enrollment["schema"], enrollment["installation_sha256"], enrollment["release_sha256"],
                 enrollment["publisher_uid"]) == ("uif.foo-normal-custody-publisher-enrollment/1",
                    config.installation_sha256, config.release_sha256, config.native_workspace_endpoint.uid)
            and type(enrollment["receipt_root"]) is str,
            "foo_socket_owner_publisher_enrollment")
    from uif.effect_authority import pinned_sha
    publisher_pin = pinned_sha(enrollment["publisher_identity_sha256"])
    directory = Path(enrollment["receipt_root"])
    require(directory.is_absolute() and ".." not in directory.parts, "foo_socket_owner_receipt_root")

    async def read(original, native):
        subject = custody_original_document(original) | {
                  "native_invocation": native.invocation, "installation_sha256": config.installation_sha256}
        key = digest(subject)
        row = protected_record(directory / ("custody-" + key + ".json"))
        require(type(row) is dict and set(row) == {"schema", "subject_sha256", "receipt"}
                and row["schema"] == "uif.foo-normal-custody-publisher-readback/1"
                and row["subject_sha256"] == key and type(row["receipt"]) is dict
                and set(row["receipt"]) == {f.name for f in fields(RepositoryMetadataReceipt)},
                "foo_socket_owner_publisher_original")
        stored = row["receipt"]
        require(stored["workspace"] == str(original.workspace)
                and stored["publisher_uid"] == enrollment["publisher_uid"]
                and stored["publisher_identity_sha256"] == publisher_pin,
                "foo_socket_owner_publisher_scope")
        actual = _repository_metadata(original.workspace)
        require(actual is not None and
                tuple(getattr(actual,k) for k in ("git_directory_device","git_directory_inode",
                    "config_device","config_inode","config_sha256")) ==
                tuple(stored[k] for k in ("git_directory_device","git_directory_inode",
                    "config_device","config_inode","config_sha256")),
                "foo_socket_owner_publisher_metadata")
        return RepositoryMetadataReceipt(**(stored | {"workspace": original.workspace}))

    return read


def main(*, successor=None):
    p = argparse.ArgumentParser()
    p.add_argument("role", choices=["publisher", "custody"])
    p.add_argument("--configuration", type=Path, required=True)
    p.add_argument("--configuration-sha256", required=True)
    p.add_argument("--custody-profile", type=Path)
    p.add_argument("--custody-profile-sha256")
    args = p.parse_args()
    require(os.getresuid() == (0, 0, 0), "foo_socket_owner_root")
    if args.role == "publisher":
        asyncio.run(run_foo_configured_admission_publisher(configuration_path=args.configuration,
                    configuration_sha256=args.configuration_sha256, successor=successor))
        return
    config = read_foo_normal_owner_configuration(args.configuration, args.configuration_sha256)
    profile = protected_record(args.custody_profile)
    fields = {"schema","installation_sha256","release_sha256","socket","native_gid",
              "native_unit","namespace_site","namespace_sha256","writer_root","journal_root","publisher_enrollment"}
    profile_pins = {"publisher_profile", "publisher_profile_sha256"}
    writer_pins = {"writer_launcher_profile", "writer_launcher_profile_sha256"}
    require(type(profile) is dict and digest(profile) == args.custody_profile_sha256
            and set(profile) in (fields, fields | profile_pins, fields | profile_pins | writer_pins)
            and (profile["schema"],profile["installation_sha256"],profile["release_sha256"]) ==
                ("uif.foo-normal-custody-service/1",config.installation_sha256,config.release_sha256),
            "foo_socket_owner_custody_profile")
    enrollment = protected_record(Path(profile["publisher_enrollment"]))
    read_publisher = repository_receipt_reader(config,enrollment)
    native = bind_control_systemd_identity(profile["native_unit"])
    isolation = retain_repository = resolve_writer = None
    if profile_pins <= set(profile):
        from uif.stokowski_foo_publisher_isolation import bind_foo_publisher_isolation
        isolation = bind_foo_publisher_isolation(configuration=config,
            profile_path=Path(profile["publisher_profile"]), profile_sha256=profile["publisher_profile_sha256"],
            observe_native=native)
        from uif.stokowski_foo_repository_custody_receipt import bind_foo_repository_custody_receipt
        retain_repository = bind_foo_repository_custody_receipt(configuration=config,
            enrollment=enrollment, publisher_profile=protected_record(Path(profile["publisher_profile"])))
    if writer_pins <= set(profile):
        from uif.stokowski_foo_custody_writer_proof import bind_foo_custody_writer_proof
        resolve_writer = bind_foo_custody_writer_proof(configuration=config,
            launcher_profile=Path(profile["writer_launcher_profile"]),
            launcher_sha256=profile["writer_launcher_profile_sha256"])
    from uif.stokowski_foo_normal_owner_configuration import enroll_configured_writer
    enroll_configured_writer(config, successor)
    asyncio.run(run_ordinary_custody_site(custody_endpoint=OwnerEndpoint(Path(profile["socket"]),0),
        native_uid=config.native_workspace_endpoint.uid, native_gid=profile["native_gid"],
        native_endpoint=config.native_workspace_endpoint, release_sha256=config.release_sha256,
        observe_native_process=native, read_publisher_isolation=isolation,
        retain_repository_receipt=retain_repository, resolve_writer_proof=resolve_writer,
        read_enrolled_writer=bind_retained_writer_enrollment(enrollment_root=Path(profile["writer_root"])),
        namespace_site=namespace_site(Path(profile["namespace_site"]),profile["namespace_sha256"]),
        journal_root=Path(profile["journal_root"]), read_repository_receipt=read_publisher, clock=time.time))


if __name__ == "__main__":
    main()
