"""Select the exact enrolled writer for an authenticated retained Author original."""
from pathlib import Path

from .effect_authority import pinned_sha
from .handoff_store import digest, require
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_admission_publication_transport import (
    ControlProcessIdentity, bind_control_systemd_identity,
)
from .stokowski_foo_normal_git_custody import NormalGitCustodyOriginal, writer_proof_pin
from .stokowski_foo_normal_owner_configuration import read_foo_normal_owner_configuration
from .stokowski_foo_ordinary_custody_site import EnrolledStockWriter


def bind_foo_custody_writer_proof(*, configuration, launcher_profile, launcher_sha256,
                                  observe_identity=bind_control_systemd_identity):
    launcher = protected_record(launcher_profile)
    require(type(launcher) is dict and launcher.get("schema") == "uif.foo-configured-normal-launcher/1"
            and digest(launcher) == pinned_sha(launcher_sha256)
            and callable(observe_identity), "foo_custody_writer_launcher")
    owner = launcher["owner"]
    require(read_foo_normal_owner_configuration(Path(owner["path"]), owner["sha256"]) == configuration,
            "foo_custody_writer_owner")
    site = launcher["stock"]
    service, workspace_root = site["release"] + ".service", configuration.workspace_root
    require(site["workspace_root"] == str(workspace_root) and type(site["uid"]) is int and site["uid"] > 0,
            "foo_custody_writer_scope")
    meta_path = Path(launcher["stock_metadata"])
    metadata = protected_record(meta_path)
    keys = ("account_sha256", "credential_epoch_sha256", "client_build_sha256")
    require(metadata["service"] == service and metadata["socket"] == site["socket"]
            and metadata["client_build_sha256"] == pinned_sha(site["build_sha256"]),
            "foo_custody_writer_metadata")
    expected = tuple(pinned_sha(metadata[field]) for field in keys)
    current = observe_identity(service)

    def resolve(original):
        require(type(original) is NormalGitCustodyOriginal and original.workspace.parent == workspace_root,
                "foo_custody_writer_original")
        proof = writer_proof_pin(original.writer_proof)
        require(proof is not None and (proof["service"], proof["uid"]) == (service, site["uid"])
                and tuple(proof[field] for field in keys) == expected,
                "foo_custody_writer_enrollment")
        require(current() == ControlProcessIdentity(proof["pid"], proof["invocation"])
                and protected_record(meta_path) == metadata
                and protected_record(launcher_profile) == launcher,
                "foo_custody_writer_incarnation_changed")
        return EnrolledStockWriter(pinned_sha(original.author_original_sha256), service, site["uid"],
                                   site["build_sha256"], workspace_root)

    return resolve
