"""Join an enrolled Foo Author site to the existing Native launcher and roster."""

from contextlib import ExitStack, contextmanager, nullcontext
from dataclasses import dataclass
from inspect import iscoroutinefunction

from .stokowski_dynamic_roster import ProviderEnrollment, QualifiedModelRoster
from .stokowski_mixed_routing import MixedRoutingRelease, bind_mixed_routing


def _async(callable_):
    return iscoroutinefunction(callable_) or iscoroutinefunction(getattr(callable_, "__call__", None))


@dataclass(frozen=True)
class FooPreparedAuthorReservation:
    enrollment: ProviderEnrollment
    reserve: object


@dataclass(frozen=True)
class FooAuthorRuntimePorts:
    """Supplied only by the independently pinned Foo Author site.

    No credential, claim or provider catalogue is inferred from a profile.
    The selector supplies the real Native admission/binding implementations
    and the protected completion sink, plus the same-release sender factory.
    """

    read_admission: object
    bind_dispatch: object
    settle_dispatch: object
    prepare_release: object
    owner_lifecycle: object
    prepared_author: FooPreparedAuthorReservation | None = None
    continue_dispatch: object | None = None
    normal_delivery_ready: object | None = None
    install_permission: object | None = None

    def __post_init__(self):
        if (not callable(self.read_admission) or _async(self.read_admission)
                or not callable(self.bind_dispatch) or _async(self.bind_dispatch)
                or not callable(self.settle_dispatch) or not _async(self.settle_dispatch)
                or not callable(self.prepare_release) or _async(self.prepare_release)
                or not callable(self.owner_lifecycle) or _async(self.owner_lifecycle)
                or self.normal_delivery_ready is not None and (
                    not callable(self.normal_delivery_ready) or _async(self.normal_delivery_ready))
                or self.continue_dispatch is not None and (
                    not callable(self.continue_dispatch) or not _async(self.continue_dispatch))
                or self.install_permission is not None and (
                    not callable(self.install_permission) or _async(self.install_permission))
                or (self.prepared_author is not None and (
                    type(self.prepared_author) is not FooPreparedAuthorReservation
                    or not callable(self.prepared_author.reserve)
                ))):
            raise ValueError("Author requires its existing scoped Native and sender owner callbacks")


class FooAuthorStartup:
    """Expose new Author admission only through the same mounted Native runtime."""

    def __init__(self, ports):
        if type(ports) is not FooAuthorRuntimePorts:
            raise ValueError("Expected the protected Foo Author site")
        self._ports = ports
        self._roster_mounted = False
        self._owner_running = False

    def launcher_ports(self):
        """Provide callbacks for configure(..., assess_only=True); never unpause."""
        def admitted(project, issue_id, scope_sha256):
            if self._roster_mounted and self._owner_running:
                return self._ports.read_admission(project, issue_id, scope_sha256)
            return None

        ports = {
            "author_admission": admitted,
            "bind_author_dispatch": self._ports.bind_dispatch,
            "settle_author_dispatch": self._ports.settle_dispatch,
        }
        if self._ports.continue_dispatch is not None:
            ports["continue_author_dispatch"] = self._ports.continue_dispatch
        if self._ports.normal_delivery_ready is not None:
            ports["normal_delivery_ready"] = self._ports.normal_delivery_ready
        return ports

    def prepare_roster(self, base, publication):
        """Attach Authority's sender to the final existing mixed release."""
        if type(base) is not MixedRoutingRelease or self._roster_mounted:
            raise ValueError("Use the final existing Foo roster exactly once")
        roster = base.model_roster
        with roster.prepare_enrollment() if type(roster) is QualifiedModelRoster else nullcontext():
            return self._prepare_roster(base, publication)

    def _prepare_roster(self, base, publication):
        roster = base.model_roster
        existing_sources = roster.enrolled_sources() if type(roster) is QualifiedModelRoster else ()
        completed = self._ports.prepare_release(base, publication)
        if type(completed) is not MixedRoutingRelease:
            raise ValueError("Author did not return a protected mixed release")
        for field in (
            "guarded_review", "ordinary_hosted_reviews", "ordinary_publisher", "check_requirements",
            "openrouter_catalogue", "composition", "model_roster", "authorize_dynamic_routes",
            "delivery_ports", "protected_publisher", "native_terminal_port",
            "native_stage_policies", "native_managed_projects",
        ):
            if getattr(completed, field) is not getattr(base, field):
                raise ValueError("Author composition changed an existing non-Author binding")
        for field in ("refresh_ordinary_assessment", "ordinary_assessment_authority"):
            if getattr(completed, field, None) is not getattr(base, field, None):
                raise ValueError("Author composition replaced dynamic Assess evidence")
        current_sources = roster.enrolled_sources() if type(roster) is QualifiedModelRoster else ()
        added_sources = tuple(source for source in current_sources
                              if not any(source is previous for previous in existing_sources))
        owner = base.observe_owner
        if (not all(any(source is previous for source in current_sources) for previous in existing_sources)
                or any((source.enrollment.workspace_id, source.enrollment.project_id,
                        source.enrollment.repository, source.enrollment.roles)
                       != (owner.workspace_id, owner.project_id, owner.repository, frozenset({"author"}))
                       for source in added_sources)):
            raise ValueError("Author composition changed protected roster enrollment")
        if (not all(adapter in completed.discovery.adapters for adapter in base.discovery.adapters)
                or not all(diagnostic in completed.discovery.diagnostics for diagnostic in base.discovery.diagnostics)
                or not all(sender in completed.hosted for sender in base.hosted)
                or not all(route in completed.observe_owner.routes for route in base.observe_owner.routes)
                or (completed.observe_owner.workspace_root, completed.observe_owner.workspace_id,
                    completed.observe_owner.project_id, completed.observe_owner.repository)
                != (base.observe_owner.workspace_root, base.observe_owner.workspace_id,
                    base.observe_owner.project_id, base.observe_owner.repository)
                or not (added_sources or self._has_added_sender(base, completed))):
            raise ValueError("Author changed existing roster ownership or has no protected sender")
        old_assess, new_assess = base.stock_assessment, completed.stock_assessment
        if (old_assess is None) != (new_assess is None) or (
            old_assess is not None
            and (new_assess.route, new_assess.stock, new_assess.owner)
            != (old_assess.route, old_assess.stock, completed.observe_owner)
        ):
            raise ValueError("Author composition replaced the existing private assessor")
        prepared_author = self._ports.prepared_author
        if prepared_author is not None:
            if not any(source.enrollment == prepared_author.enrollment for source in added_sources):
                raise ValueError("Prepared Author does not belong to a newly mounted sender")

            async def reserve_prepared(stage, prompt, assert_current, prepare_once):
                if stage.workspace.parent != owner.workspace_root:
                    return NotImplemented
                if not self._roster_mounted or not self._owner_running:
                    return None
                return await prepared_author.reserve(stage, prompt, assert_current, prepare_once)

            roster.bind_prepared_author_reserver(prepared_author.enrollment, reserve_prepared)
        return completed

    @staticmethod
    def _has_added_sender(before, after):
        return (
            after.stock_author is not None and after.stock_author is not before.stock_author
            or getattr(after, "ordinary_author_resolver", None) is not None
               and after.ordinary_author_resolver is not getattr(before, "ordinary_author_resolver", None)
            or after.ordinary_author_port is not None and after.ordinary_author_port is not before.ordinary_author_port
            or any(row not in before.hosted and row[0].roles == frozenset({"author"}) for row in after.hosted)
        )

    def install_roster(self, base, orchestrator, publication, *, preserve_assess=False):
        """Install one roster; only success exposes scoped Author admissions."""
        if self._roster_mounted:
            raise ValueError("Use the final existing Foo roster exactly once")
        try:
            roster = base.model_roster
            with roster.prepare_enrollment() if type(roster) is QualifiedModelRoster else nullcontext():
                prepared = self.prepare_roster(base, publication)
                install = bind_mixed_routing(prepared)
        except (OSError, ValueError, TypeError, ImportError, KeyError) as exc:
            if not preserve_assess:
                raise
            # Only fall back before any Native hooks have been installed.
            # A partially applied hook chain cannot safely be installed again.
            print("UIF Author sender not enrolled; Assess remains mounted: " + type(exc).__name__, flush=True)
            bind_mixed_routing(base)(orchestrator, publication)
            return base
        install(orchestrator, publication)
        if self._ports.install_permission is not None:
            self._ports.install_permission(orchestrator, publication, prepared)
        self._roster_mounted = True
        return prepared

    @contextmanager
    def owner_running(self, owner):
        """Serve the enrolled lifecycle only around the existing UIF owner."""
        if not self._roster_mounted or getattr(owner, "project_name", None) != "UIF":
            yield
            return
        if self._owner_running:
            raise ValueError("A different Author owner must not share this runtime")
        with ExitStack() as stack:
            try:
                stack.enter_context(self._ports.owner_lifecycle(owner))
            except (OSError, ValueError, TypeError, ImportError, KeyError, RuntimeError) as exc:
                print("UIF Author observer not enrolled; Assess remains mounted: "
                      + type(exc).__name__, flush=True)
                yield
                return
            self._owner_running = True
            try:
                yield
            finally:
                self._owner_running = False


def build_enrolled_foo_author_ports(*, composition, installation_sha256, release_sha256,
                                    read_control_decision, observe_workspace, resolve_terminal_route,
                                    prepare_release, prepared_author=None, continue_dispatch=None, normal_delivery_ready=None, normal_delivery_restore=None, read_retained_control_decision=None, read_reclaimed_admission=None, observe_retained_workspace=None):
    """Compose the selected Foo role using only enrolled readers and senders.

    Called by the pinned outer owner site. The three site readers/factories are
    not sourced from a tracker issue, environment variable or public catalogue.
    This binds no listeners and performs no claims, filesystem preparation or
    provider calls until its callers enter the existing Native lifecycle.
    """
    from pathlib import Path

    from .effect_authority import pinned_sha
    from .stokowski_cloudflare.author_terminal_lifecycle import (
        bind_foo_native_author_completion_reader, mount_foo_native_author_observers,
    )
    from .stokowski_cloudflare.native_composition import NativeComposition
    from .stokowski_cloudflare.remote_authority import RemoteAuthority, UnixAuthorityTransport
    from .stokowski_writable_author_runtime import bind_writable_author_runtime
    from .stokowski_writable_native_admission import bind_native_author_admission

    if normal_delivery_restore is not None:
        if not callable(normal_delivery_restore) or _async(normal_delivery_restore):
            raise ValueError("Expected the enrolled synchronous normal recovery reader")
        composition.install_normal_delivery_reader(normal_delivery_restore)
    installation = pinned_sha(installation_sha256)
    release = pinned_sha(release_sha256)
    if (type(composition) is not NativeComposition
            or not all(callable(callback) and not _async(callback) for callback in (
                read_control_decision, observe_workspace, resolve_terminal_route, prepare_release,
            ))):
        raise ValueError("Expected the enrolled local Author owner and exact site readers")
    remote = composition.remote
    if read_reclaimed_admission is not None and (
            not callable(read_reclaimed_admission) or _async(read_reclaimed_admission)):
        raise ValueError("Expected the enrolled reclaimed Author decision reader")
    if observe_retained_workspace is not None and (
            not callable(observe_retained_workspace) or _async(observe_retained_workspace)):
        raise ValueError("Expected the enrolled retained Author workspace reader")
    if (type(remote) is not RemoteAuthority or type(remote.transport) is not UnixAuthorityTransport
            or (remote.transport._unix_path, remote.transport._unix_uid, remote.transport._unix_dir_uid)
            != (Path("/run/uif-local-authority-candidate/native.sock"), 0, 0)):
        raise ValueError("Expected the enrolled Foo Native authority socket")

    read_admission = bind_native_author_admission(
        workspace_root=Path("/var/lib/uif-stokowski/native-core-workspaces/uif"), native_uid=1000,
        native_identity=remote.identity, installation_sha256=installation,
        read_control_decision=read_control_decision, observe_grant=remote.observe_native_assignment,
        observe_workspace=observe_workspace,
    )
    read_completion = bind_foo_native_author_completion_reader(release_sha256=release)
    runtime = bind_writable_author_runtime(
        composition=composition, native_uid=1000, read_admission=read_admission,
        observe_workspace=observe_retained_workspace or observe_workspace, resolve_terminal_route=resolve_terminal_route,
        read_control_completion=read_completion,
        read_retained_decision=read_retained_control_decision or read_control_decision,
        read_reclaimed_admission=read_reclaimed_admission,
    )
    composition.install_writable_author_runtime(runtime)

    def owner_lifecycle(owner):
        return mount_foo_native_author_observers(
            composition=composition, owner=owner, author_runtime=runtime,
            resolve_terminal_route=resolve_terminal_route, release_sha256=release,
        )

    def install_permission(orchestration, publication, prepared):
        from .stokowski_scoped_author_permission import install_scoped_author_permission
        installed = install_scoped_author_permission(orchestration, publication, composition=composition,
            stage_policies=prepared.native_stage_policies, managed_projects=prepared.native_managed_projects)
        if installed is True:
            from .stokowski_normal_candidate_checkpoint import install_stock_author_original_retention
            install_stock_author_original_retention(orchestration,publication,composition)
        return installed

    return FooAuthorRuntimePorts(
        runtime.read_dispatch_admission or read_admission, runtime.bind_author_dispatch, runtime.settle_author_dispatch,
        prepare_release, owner_lifecycle, prepared_author, continue_dispatch, normal_delivery_ready,
        install_permission,
    )
