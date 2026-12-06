"""Read the enrolled optional tool settings of one stock Codex thread."""
from dataclasses import dataclass
from pathlib import PurePosixPath
from uuid import UUID


_KNOWN_FEATURES = frozenset({
    "apps", "browser_use", "browser_use_external", "computer_use", "hooks",
    "image_generation", "in_app_browser", "multi_agent", "multi_agent_v2",
    "plugins", "remote_plugin",
})
_FEATURE_PAGE_LIMIT = 200
_MAX_FEATURE_PAGES = 4


@dataclass(frozen=True)
class StockThreadToolPolicy:
    """Disable hooks at creation plus the features specified by the owner."""

    disabled_features: frozenset[str]

    def __post_init__(self):
        if type(self.disabled_features) is not frozenset or not self.disabled_features <= _KNOWN_FEATURES:
            raise ValueError("Invalid enrolled stock thread feature policy")
        # Checking the inventory after thread/start is too late for a startup hook.
        object.__setattr__(self, "disabled_features", self.disabled_features | {"hooks"})

    def thread_overrides(self):
        return {f"features.{name}": False for name in sorted(self.disabled_features)}


@dataclass(frozen=True)
class StockThreadToolEvidence:
    thread_id: str
    workspace: str
    disabled_features: frozenset[str]
    disabled_hook_count: int


async def verify_stock_start_requirements(rpc, policy):
    """Refuse managed requirements that would override the restricted launch."""
    reply = await rpc.request("configRequirements/read", {})
    if type(reply) is not dict or "requirements" not in reply:
        raise ValueError("Missing stock startup requirements")
    requirements = reply["requirements"]
    if requirements is None:
        return
    if type(requirements) is not dict:
        raise ValueError("Invalid stock startup requirements")
    features = requirements.get("featureRequirements")
    if features is not None and (
        type(features) is not dict
        or any(features[name] is not False for name in policy.disabled_features if name in features)
    ):
        raise ValueError("Managed requirements conflict with the enrolled stock features")
    hooks = requirements.get("hooks")
    if hooks is not None and (
        type(hooks) is not dict or any(value not in (None, []) for value in hooks.values())
    ):
        raise ValueError("Managed startup hooks are outside the enrolled stock policy")


async def _read_thread_features(rpc, thread_id):
    features = {}
    params = {"threadId": thread_id, "limit": _FEATURE_PAGE_LIMIT}
    cursors = set()
    for _ in range(_MAX_FEATURE_PAGES):
        reply = await rpc.request("experimentalFeature/list", params)
        rows = reply.get("data") if type(reply) is dict else None
        if type(rows) is not list or len(rows) > _FEATURE_PAGE_LIMIT or "nextCursor" not in reply:
            raise ValueError("Invalid stock thread feature inventory")
        for row in rows:
            name = row.get("name") if type(row) is dict else None
            if type(name) is not str or not name or name in features or type(row.get("enabled")) is not bool:
                raise ValueError("Invalid stock thread feature inventory")
            features[name] = row["enabled"]
        cursor = reply["nextCursor"]
        if cursor is None:
            return features
        if type(cursor) is not str or not cursor or len(cursor) > 256 or cursor in cursors:
            raise ValueError("Invalid stock thread feature cursor")
        cursors.add(cursor)
        params = {**params, "cursor": cursor}
    raise ValueError("Incomplete stock thread feature inventory")


async def _read_thread_hooks(rpc, thread_id, workspace):
    reply = await rpc.request("hooks/list", {"threadId": thread_id})
    rows = reply.get("data") if type(reply) is dict else None
    if type(rows) is not list or len(rows) != 1 or type(rows[0]) is not dict:
        raise ValueError("Invalid stock thread hook inventory")
    row = rows[0]
    hooks = row.get("hooks")
    if (row.get("cwd") != workspace or row.get("errors") != [] or row.get("warnings") != []
            or type(hooks) is not list
            or any(type(hook) is not dict or hook.get("enabled") is not False for hook in hooks)):
        raise ValueError("Stock thread hook inventory is not closed")
    return len(hooks)


async def read_stock_thread_tools(
    rpc, *, thread_id: str, workspace: str, policy: StockThreadToolPolicy,
) -> StockThreadToolEvidence:
    """Observe the loaded thread on its existing RPC connection without reading turns."""
    if (type(policy) is not StockThreadToolPolicy or type(thread_id) is not str
            or type(workspace) is not str or not PurePosixPath(workspace).is_absolute()
            or str(UUID(thread_id)) != thread_id):
        raise ValueError("Invalid stock thread tool scope")
    reply = await rpc.request("thread/read", {"threadId": thread_id, "includeTurns": False})
    thread = reply.get("thread") if type(reply) is dict else None
    if (type(thread) is not dict or thread.get("id") != thread_id or thread.get("cwd") != workspace
            or thread.get("ephemeral") is not True):
        raise ValueError("Stock thread tool scope changed")

    features = await _read_thread_features(rpc, thread_id)
    if any(features.get(name) is not False for name in policy.disabled_features):
        raise ValueError("Enrolled stock thread features are not disabled")
    hook_count = await _read_thread_hooks(rpc, thread_id, workspace)
    return StockThreadToolEvidence(thread_id, workspace, policy.disabled_features, hook_count)
