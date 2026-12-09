"""Join the existing private Codex writer and the enrolled Foo Author runtime."""

from dataclasses import dataclass
from typing import Callable

from .provider_discovery import Adapter
from .provider_pool import ProviderRoute
from .stokowski_cloudflare.stock_codex import StockCodexBinding
from .stokowski_foo_author_runtime import build_enrolled_foo_author_ports
from .stokowski_foo_writer_site import prepare_foo_writer_release
from .stokowski_stock_thread_tools import StockThreadToolPolicy


@dataclass(frozen=True)
class FooStockAuthorSender:
    """Reviewable shape for the private writer owner's existing inputs.

    The selected site's protected source must provide these inputs. This
    module does not derive a credential epoch, tool policy, account allowance
    or writer grant from a running PID or a bare workspace.
    """

    release: str
    route: ProviderRoute
    stock: StockCodexBinding
    owner_pid: Callable
    credential_epoch: Callable
    verify_enrolled_policy: Callable
    limit_id: str
    max_turn_seconds: int
    author_adapter: Adapter
    read_author_grant: Callable
    thread_tool_policy: StockThreadToolPolicy


def build_enrolled_foo_stock_author_ports(*, composition, installation_sha256, release_sha256,
                                          read_control_decision, observe_workspace, sender):
    """Bind one enrolled withholdable writer, preserving the base Assess release.

    The stock adapter owns included quota and cooling down. The Native
    admission/settlement factory owns the exact authority and checkout. Both
    ends share the same route object; terminal verification never looks it up
    from an untrusted payload or a mutable discovery snapshot.
    """
    if (type(sender) is not FooStockAuthorSender or type(sender.route) is not ProviderRoute
            or (sender.route.provider, sender.route.client, sender.route.repository, sender.route.roles)
            != ("codex", "codex", "maldous/uif", frozenset({"author"}))
            or type(sender.stock) is not StockCodexBinding
            or type(sender.author_adapter) is not Adapter or sender.author_adapter.route != sender.route
            or type(sender.thread_tool_policy) is not StockThreadToolPolicy
            or not all(callable(fn) for fn in (sender.owner_pid, sender.credential_epoch,
                       sender.verify_enrolled_policy, sender.read_author_grant))):
        raise ValueError("Expected the protected private Foo Codex Author sender")

    def prepare(base, publication):
        return prepare_foo_writer_release(
            base, release=sender.release, route=sender.route, stock=sender.stock,
            owner_pid=sender.owner_pid, credential_epoch=sender.credential_epoch,
            verify_enrolled_policy=sender.verify_enrolled_policy, limit_id=sender.limit_id,
            max_turn_seconds=sender.max_turn_seconds, author_adapter=sender.author_adapter,
            read_author_grant=sender.read_author_grant, thread_tool_policy=sender.thread_tool_policy,
        )(publication)

    def resolve(admission, receipt):
        route = sender.route
        if (type(receipt) is not dict
                or tuple(receipt.get(k) for k in ("route_id", "client", "model", "role"))
                != (route.route_id, route.client, route.model, "author")
                or (admission.assignment.scope.key.workspace_id, admission.assignment.scope.key.project_id)
                != (route.workspace_id, route.project_id)):
            return None
        return route

    return build_enrolled_foo_author_ports(
        composition=composition, installation_sha256=installation_sha256,
        release_sha256=release_sha256, read_control_decision=read_control_decision,
        observe_workspace=observe_workspace, resolve_terminal_route=resolve,
        prepare_release=prepare,
    )
