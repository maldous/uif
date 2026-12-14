"""Entrypoint shared by the three pinned members of the normal Native launcher."""
import base64
from pathlib import Path

from .effect_authority import pinned_sha
from .handoff_store import digest, require
from .stokowski_cloudflare.ordinary_foo_control_host_binding import _material as control_material
from .stokowski_cloudflare.ordinary_foo_native_host_binding import _config, _material, _source_reader
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_author_owner_site import bind_retained_author_source_reader
from .stokowski_foo_native_source_refill import bind_foo_native_source_refill
from .stokowski_foo_normal_author_startup import bind_foo_normal_author_startup
from .stokowski_foo_normal_owner_configuration import read_foo_normal_owner_configuration
from .stokowski_foo_normal_publisher_profile import bind_foo_enrolled_publisher_profile
from .stokowski_foo_normal_review_owner import review_is_ready
from .stokowski_foo_normal_startup import FooNormalLauncherHooks, bind_foo_normal_selected_delivery
from .stokowski_foo_ordinary_stock_policy import OrdinaryStockHost


def _path(value):
    require(type(value) is str and Path(value).is_absolute() and Path(value) != Path("/")
            and ".." not in Path(value).parts,"foo_configured_launcher_path")
    return Path(value)


def _reference(profile, key):
    row = profile[key]
    require(type(row) is dict and set(row) == {"path","sha256"},"foo_configured_launcher_reference")
    return _path(row["path"]), pinned_sha(row["sha256"])


def _recovery(profile, config):
    """Keep the incumbent profile unchanged until the paired owners are selected."""
    if "publish_recovery" not in profile:
        return None, {}
    from .stokowski_foo_plan_ready_outbox import ProtectedOutbox
    from .stokowski_foo_publish_fence import PublishFence
    from .stokowski_foo_admission_publication_transport import bind_control_systemd_identity

    row = profile["publish_recovery"]
    require(type(row) is dict and set(row) - {"installer_socket", "probe_unit"} == {
        "native_unit", "installer_unit", "seal_root", "seal_device", "seal_inode",
        "plan_outbox", "plan_ack_root"}, "foo_configured_recovery")
    publisher_path, pin = _reference(profile, "publisher")
    publisher = protected_record(publisher_path)
    units = row["native_unit"], row["installer_unit"]
    require(digest(publisher) == pin and publisher["native_unit"] == units[0]
            and units[1] not in (units[0], config.control_unit, profile["deployment_unit"],
                                 profile["custody_unit"]), "foo_configured_recovery_roles")
    for unit in units:
        bind_control_systemd_identity(unit)
    seal, outbox, ack = (_path(row[k]) for k in ("seal_root", "plan_outbox", "plan_ack_root"))
    protected = (config.workspace_root, config.plan_heads, config.plan_records, config.stage_policies,
                 config.admission_leaves, config.publisher_journal, _path(profile["journal_root"]),
                 _path(profile["event_root"]), _path(profile["evidence_root"]))
    roots = (seal, outbox, ack)
    require(all(not a.is_relative_to(b) and not b.is_relative_to(a)
                for i, a in enumerate(roots) for b in roots[i+1:] + protected),
            "foo_configured_recovery_roots")
    fence = PublishFence(seal, config.installation_sha256, row["seal_device"], row["seal_inode"])
    ports = dict(restart_units=units, plan_ready_outbox=ProtectedOutbox(outbox), plan_ready_ack_root=ack)
    if "installer_socket" in row:
        endpoint = OwnerEndpoint(_path(row["installer_socket"]), 0)
        require(endpoint.path not in {config.publisher_endpoint.path, config.control_endpoint.path,
                config.native_workspace_endpoint.path, _path(profile["deployment_socket"])},
                "foo_configured_recovery_socket")
        ports["install_notice"] = endpoint, pin
    if "probe_unit" in row:
        unit = row["probe_unit"]
        require("install_notice" in ports and unit not in (*units, config.control_unit,
            profile["deployment_unit"], profile["custody_unit"]), "foo_configured_recovery_probe")
        bind_control_systemd_identity(unit)
        ports["probe_unit"] = unit
    return fence, ports


def bind_configured_normal_launcher(*, profile_path, profile_sha256, held_native=None,
                                    successor_writer=None):
    profile = protected_record(profile_path)
    require(type(profile) is dict and set(profile) - {"publish_recovery", "effect_stream"} == {"schema","owner","publisher","source","review",
            "author_manifest","author_manifest_sha256","stock","stock_metadata","stock_class",
            "control_material","deployment_socket","deployment_unit","custody_unit",
            "journal_root","event_root","evidence_root"}
            and profile["schema"] == "uif.foo-configured-normal-launcher/1"
            and digest(profile) == pinned_sha(profile_sha256),"foo_configured_launcher_profile")
    reference = _reference(profile,"owner")
    config = read_foo_normal_owner_configuration(*reference)
    fence, recovery = _recovery(profile, config)
    require((held_native is None) == (config.writer_barrier is None), 'foo_held_launcher_barrier')
    require(successor_writer is None or config.writer_barrier is not None,
            'foo_held_launcher_successor')
    if held_native is not None:
        from .stokowski_foo_held_transport import HeldNativePort
        require(type(held_native) is HeldNativePort and 'effect_stream' in profile
                and 'probe_unit' in recovery and 'restart_units' in recovery, 'foo_held_launcher_binding')
        held_native.check_roles(config=config, native_unit=recovery['restart_units'][0],
            installer_unit=recovery['restart_units'][1], probe_unit=recovery['probe_unit'])
        recovery['held_native'] = held_native
    publisher_path,publisher_pin = _reference(profile,"publisher")
    source_path,source_pin = _reference(profile,"source")
    review_path,review_pin = _reference(profile,"review")
    class_path,class_pin = _reference(profile,"stock_class")
    material,completion,bundles = _material(_config())
    control = control_material(protected_record(_path(profile["control_material"])))
    require(material.installation_sha256 == control.installation_sha256 == config.installation_sha256
            and material.release_binding_sha256 == control.release_binding_sha256 == config.release_sha256
            and completion == config.control_endpoint, "foo_configured_launcher_host")
    source = _source_reader(bundles)
    retained_source = bind_retained_author_source_reader(bundles)
    stock = profile["stock"]
    require(type(stock) is dict and set(stock) == {"release","uid","gid","build_sha256","policy_sha256",
            "workspace_root","policy","profile","binary","socket"}, "foo_configured_launcher_stock")
    host = OrdinaryStockHost(**(stock | {name:_path(stock[name]) for name in
        ("workspace_root","policy","profile","binary","socket")}))
    manifest = base64.b64decode(profile["author_manifest"],validate=True)
    owner = {}

    def build_author(*, composition, orchestration, publication):
        port, custody_ready = bind_foo_enrolled_publisher_profile(config=config,composition=composition,
            profile_path=publisher_path,profile_sha256=publisher_pin,observe_current_source=source,
            publish_fence=fence)
        refill = bind_foo_native_source_refill(config=config,composition=composition,
            profile_path=source_path,profile_sha256=source_pin,observe_source=source)
        def review_ready(_):
            return review_is_ready(author_enrollment=owner["author"].enrollment)
        author = bind_foo_normal_author_startup(config=config,composition=composition,
            orchestration=orchestration,publication=publication,manifest=manifest,
            manifest_sha256=profile["author_manifest_sha256"],host=host,
            metadata_path=_path(profile["stock_metadata"]),class_policy_path=class_path,
            class_policy_sha256=class_pin,journal_root=material.journal_root,observe_source=source,
            observe_retained_source=retained_source,control_identity=control.control_identity,
            review_owner_ready=review_ready,publisher_owner_ready=custody_ready)
        owner.update(author=author,publisher=port,refill=refill)
        return author

    def build_delivery(*, config, composition, publication, author, release):
        require(author is owner["author"], "foo_configured_launcher_author_owner")
        refill=owner["refill"]
        # The Author ports were built before installing the Assess roster. Keep
        # the same original while role assembly binds the configured listeners.
        def mounted(*, assembly, stop, composition, inputs):
            return inputs
        return bind_foo_normal_selected_delivery(config=config,composition=composition,
            publication=publication,author=author,release=release,publisher=owner["publisher"],
            review_configuration=review_path,review_configuration_sha256=review_pin,
            mounted_author_site=mounted,deployment_endpoint=OwnerEndpoint(_path(profile["deployment_socket"]),0),
            deployment_unit=profile["deployment_unit"],custody_unit=profile["custody_unit"],
            journal_root=_path(profile["journal_root"]),event_root=_path(profile["event_root"]),
            evidence_root=_path(profile["evidence_root"]),observe_refresh=refill.observe_refresh,
            refresh_source=refill.refresh_source,select_standing_source=refill.select_standing_source,
            can_refill=refill.can_refill,request_refill=refill.request_refill,
            normal_workspace_reference=reference,source_owner_unit=refill.source_owner_unit,
            **recovery)
    if "effect_stream" in profile:
        from .stokowski_foo_effect_feed import start_enrolled_reporting
        require(fence is not None, "foo_effect_stream_requires_recovery")
        if held_native is not None:
            from .stokowski_foo_writer_barrier import DeferredSuccessor, enroll_writer
            from .stokowski_foo_writer_barrier import selected_owner_release
            require(selected_owner_release(held_native.binding, config) == held_native.binding.row['release_sha256'],
                    'foo_held_selected_release')
            if successor_writer is not None:
                require(type(successor_writer) is DeferredSuccessor, 'foo_held_launcher_successor')
                successor_writer.check_scope(held_native.binding, config)
            enroll_writer(held_native.binding.barrier, deferred=successor_writer)
        start_enrolled_reporting(profile["effect_stream"], "native",
                                 profile["publish_recovery"]["native_unit"])
    return FooNormalLauncherHooks(config=config,build_author=build_author,build_delivery=build_delivery)
