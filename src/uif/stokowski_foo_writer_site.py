"""Compose the enrolled Foo stock writer without changing other native roles."""

from dataclasses import replace
import hashlib
import os
from pathlib import Path
import stat

from .provider_discovery import Adapter, NormalProviderDiscovery
from .provider_pool import ProviderRoute
from .stokowski_cloudflare.stock_codex import StockCodexBinding
from .stokowski_mixed_routing import MixedRoutingRelease, bind_mixed_routing
from .stokowski_native_stock_author import bind_stock_native_author
from .stokowski_ordinary_route_owner import OrdinaryRouteOwner
from .stokowski_stock_launch_boundary import bind_stock_writer_isolation
from .stokowski_stock_author_grant import bind_stock_author_grant


_NATIVE_ROOT = Path("/var/lib/uif-stokowski/native-core-workspaces/uif")


def _private_socket_identity(path):
    root = path.parent.parent.lstat()
    runtime = path.parent.lstat()
    listener = path.lstat()
    if (
        not stat.S_ISDIR(root.st_mode) or root.st_uid != 0 or root.st_mode & 0o022
        or not stat.S_ISDIR(runtime.st_mode) or runtime.st_uid not in (0, 1000) or runtime.st_mode & 0o022
    ):
        return None
    identity = (root.st_dev, root.st_ino, runtime.st_dev, runtime.st_ino, listener.st_dev, listener.st_ino)
    if stat.S_ISLNK(listener.st_mode):
        # Codex 0.171 publishes an alias to the hash of the absolute advertised
        # path. Recognize only that native layout; never follow arbitrary links.
        if path.parent.parent != Path("/run") or listener.st_uid != 1000:
            return None
        daemon_path = Path("/tmp/codex-daemon-1000")
        target_path = daemon_path / hashlib.sha256(os.fsencode(path)).hexdigest()
        try:
            if os.readlink(path) != str(target_path):
                return None
            temporary = daemon_path.parent.lstat()
            daemon = daemon_path.lstat()
            target = target_path.lstat()
        except OSError:
            # An invisible target (including a different PrivateTmp namespace)
            # cannot authenticate the alias in this caller's namespace.
            return None
        if (
            not stat.S_ISDIR(temporary.st_mode) or temporary.st_uid != 0
            or not temporary.st_mode & stat.S_ISVTX
            or not stat.S_ISDIR(daemon.st_mode) or daemon.st_uid != 1000
            or stat.S_IMODE(daemon.st_mode) != 0o700
            or not stat.S_ISSOCK(target.st_mode) or target.st_uid != 1000
            or stat.S_IMODE(target.st_mode) != 0o600
        ):
            return None
        return (*identity, temporary.st_dev, temporary.st_ino,
                daemon.st_dev, daemon.st_ino, target.st_dev, target.st_ino)
    if not stat.S_ISSOCK(listener.st_mode) or listener.st_uid not in (0, 1000):
        return None
    # A foreign user must not both traverse the runtime directory and connect
    # to the App Server. Owner-only directories can protect permissive sockets.
    def foreign_access(info, group_bit, other_bit):
        return bool(info.st_mode & other_bit or (info.st_mode & group_bit and info.st_gid not in (0, 1000)))

    if foreign_access(runtime, 0o010, 0o001) and foreign_access(listener, 0o020, 0o002):
        return None
    return identity


def prepare_foo_writer_release(base, *, release, route, stock, owner_pid, credential_epoch,
                               verify_enrolled_policy, limit_id, max_turn_seconds, capture_authority=None,
                               author_adapter=None, read_author_grant=None, thread_tool_policy=None, helper_search_path=None):
    """Return a publication-bound finalizer for the enrolled mixed release.

    The finalizer returns the release with its protected writer attached.
    Other role installers can consume that release before installing the
    roster. Preparation and finalization do not install hooks or connect
    to the candidate listener.
    """
    if (
        type(base) is not MixedRoutingRelease or type(base.discovery) is not NormalProviderDiscovery
        or type(base.observe_owner) is not OrdinaryRouteOwner or base.stock_author is not None
        or type(route) is not ProviderRoute or type(stock) is not StockCodexBinding
        or not all(callable(reader) for reader in (
            owner_pid, credential_epoch, verify_enrolled_policy,
        ))
    ):
        raise ValueError("Expected the separately enrolled Foo stock writer")
    if ((capture_authority is None) == (read_author_grant is None)
            or not callable(read_author_grant if capture_authority is None else capture_authority)):
        raise ValueError("Expected exactly one protected author grant source")
    owner = base.observe_owner
    if (
        owner.workspace_root != _NATIVE_ROOT or owner.repository != "maldous/uif"
        or (route.provider, route.client, route.repository, route.roles)
        != ("codex", "codex", owner.repository, frozenset({"author"}))
        or (route.workspace_id, route.project_id) != (owner.workspace_id, owner.project_id)
        or stock.route.model != route.model
        or type(limit_id) is not str or not limit_id
        or type(max_turn_seconds) is not int or not 1 <= max_turn_seconds <= 3600
    ):
        raise ValueError("Foo writer does not match its protected owner and discovery")

    discovery = base.discovery
    if author_adapter is None:
        if route not in owner.routes or not any(adapter.route == route for adapter in discovery.adapters):
            raise ValueError("Foo writer requires its enrolled author discovery adapter")
    else:
        if (
            type(author_adapter) is not Adapter or author_adapter.route != route
            or any(existing.route_id == route.route_id for existing in owner.routes)
            or any(adapter.route.route_id == route.route_id for adapter in discovery.adapters)
            or any(existing.route_id == route.route_id for existing, _ in base.hosted)
            or owner.native_roles is not None and "author" not in owner.native_roles
        ):
            raise ValueError("Foo writer adapter does not replace the configured author")
        enrolled = replace(owner, routes=(*owner.routes, route),
                           native_roles=None if owner.native_roles is None else owner.native_roles - {"author"})
        assessment = base.stock_assessment
        if assessment is not None:
            if assessment.owner is not owner:
                raise ValueError("Stock assessment owner differs from the installed Foo owner")
            assessment = replace(assessment, owner=enrolled)
        discovery = NormalProviderDiscovery(
            (*discovery.adapters, author_adapter), clock=discovery.clock,
            interval=discovery.interval, timeout=discovery.timeout, diagnostics=discovery.diagnostics,
        )
        base = replace(base, observe_owner=enrolled, discovery=discovery, stock_assessment=assessment)
        owner = enrolled

    # The release name is checked by the existing launch boundary. It selects
    # a distinct runtime sibling of the unchanged stock App Server.
    async def current_policy(prepared, peer_pid, **thread_readback):
        identity = _private_socket_identity(socket_path)
        return (
            stock.socket_path == str(socket_path)
            and identity is not None
            and await verify_enrolled_policy(prepared, peer_pid, **thread_readback) is True
            and stock.socket_path == str(socket_path)
            and _private_socket_identity(socket_path) == identity
        )

    isolated = bind_stock_writer_isolation(release, owner_pid=owner_pid,
                                           verify_enrolled_policy=current_policy)
    socket_path = Path("/run") / release / "app.sock"
    if stock.socket_path != str(socket_path):
        raise ValueError("Expected the private candidate stock writer socket")

    def finalize(publication):
        capture = capture_authority
        if read_author_grant is not None:
            capture = bind_stock_author_grant(route, publication, read_author_grant)
        author = bind_stock_native_author(
            owner, publication, route=route, stock=stock, owner_pid=owner_pid,
            credential_epoch=credential_epoch, assert_isolated=isolated,
            capture_authority=capture, limit_id=limit_id, max_turn_seconds=max_turn_seconds,
            thread_tool_policy=thread_tool_policy,
            private_home=Path("/var/lib/uif-stokowski") / release / "profile",
            helper_search_path=helper_search_path,
        )
        return replace(base, stock_author=author)

    return finalize


def install_foo_writer_on_roster(base, orchestrator, publication, *, writer_inputs=None):
    """Mount a complete existing roster, optionally with its enrolled Foo writer.

    The pinned production caller passes the assessed release *after* constructing
    the existing hosted readers, diagnostics and caps. Never install a second
    native runner around that release. Supplying writer inputs requests the
    protected writer; failures propagate instead of silently switching to a
    configured writer or reconstructing the grant from a checkout.
    """
    if writer_inputs is not None:
        if type(writer_inputs) is not dict:
            raise ValueError("Expected the protected Foo writer site inputs")
        base = prepare_foo_writer_release(base, **writer_inputs)(publication)
    bind_mixed_routing(base)(orchestrator, publication)
    return base


def bind_foo_writer_site(base, *, release, route, stock, owner_pid, credential_epoch,
                         verify_enrolled_policy, limit_id, max_turn_seconds, capture_authority=None,
                         author_adapter=None, read_author_grant=None, thread_tool_policy=None, helper_search_path=None):
    """Return the standalone protected site's `install_model_runner` export."""
    finalize = prepare_foo_writer_release(
        base, release=release, route=route, stock=stock, owner_pid=owner_pid, credential_epoch=credential_epoch,
        verify_enrolled_policy=verify_enrolled_policy, capture_authority=capture_authority, limit_id=limit_id,
        max_turn_seconds=max_turn_seconds, author_adapter=author_adapter,
        read_author_grant=read_author_grant, thread_tool_policy=thread_tool_policy,
        helper_search_path=helper_search_path,
    )

    def install_model_runner(orchestrator, publication):
        bind_mixed_routing(finalize(publication))(orchestrator, publication)

    return install_model_runner
