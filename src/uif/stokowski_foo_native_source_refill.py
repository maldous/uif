"""Connect Native's existing scheduler wake to the enrolled checkout owner."""
import asyncio
from dataclasses import dataclass
from pathlib import Path

from .effect_authority import pinned_sha
from .handoff_store import Hold, digest, require
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from .stokowski_cloudflare.ordinary_standing_source import SourceAuthority, bind_standing_source_selector
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_admission_publication_transport import bind_control_systemd_identity
from .stokowski_foo_normal_owner_configuration import FooNormalOwnerConfiguration
from .stokowski_foo_normal_source_transport import bind_foo_normal_source_client


@dataclass(frozen=True)
class FooNativeSourceRefill:
    source_owner_unit: str
    observe_refresh: object
    refresh_source: object
    select_standing_source: object
    can_refill: object
    request_refill: object


def bind_foo_native_source_refill(*, config, composition, profile_path, profile_sha256, observe_source):
    """Use one fixed protected owner and one canonical Native scheduler.

    A startup reads the profiles but does not contact either owner, queue an
    issue or unpause anything. A release event reads the new standing source
    before waking the registered Native scheduler. Nothing manually dispatches.
    """
    require(type(config) is FooNormalOwnerConfiguration and callable(observe_source)
            and isinstance(profile_path, Path) and profile_path.is_absolute(),
            "foo_native_source_refill_binding")
    profile = protected_record(profile_path)
    require(type(profile) is dict and set(profile) == {"schema","installation_sha256","release_sha256",
            "socket","source_unit","native_unit","native_gid","source_root","approval_root",
            "publication_journal","refresh_journal"}
            and (profile["schema"],profile["installation_sha256"],profile["release_sha256"]) ==
                ("uif.foo-normal-source-owner-profile/1",config.installation_sha256,config.release_sha256)
            and digest(profile) == pinned_sha(profile_sha256),
            "foo_native_source_refill_profile")
    endpoint = OwnerEndpoint(Path(profile["socket"]), 0)
    require(endpoint.path not in {e.path for e in (config.publisher_endpoint,config.control_endpoint,
                                                    config.native_workspace_endpoint)},
            "foo_native_source_refill_endpoint")
    unit = profile["source_unit"]
    select = bind_standing_source_selector(source_root=Path(profile["source_root"]),
        authorities={"UIF":SourceAuthority("maldous/uif")}, observe_source=observe_source)
    observe, refresh = bind_foo_normal_source_client(endpoint=endpoint,
        installation_sha256=config.installation_sha256, release_sha256=config.release_sha256,
        repository="maldous/uif", native_uid=config.native_workspace_endpoint.uid,
        observe_owner=bind_control_systemd_identity(unit), timeout=60)

    async def select_current(project):
        return await asyncio.to_thread(select,project)

    def eligible_owner():
        owner, loop = composition.ordinary_native_broker()._owner("UIF")
        require(owner.project_name == "UIF" and asyncio.get_running_loop() is loop
                and owner.pool is not None and not owner.pool.is_paused("UIF")
                and callable(getattr(owner, "_uif_request_refill", None)),
                "foo_native_source_refill_scheduler")
        return owner

    def can_refill():
        try:
            eligible_owner()
            return True
        except (Hold, OSError, RuntimeError, AttributeError):
            return False

    def request_refill():
        return eligible_owner()._uif_request_refill() is True

    return FooNativeSourceRefill(unit, observe, refresh, select_current, can_refill, request_refill)
