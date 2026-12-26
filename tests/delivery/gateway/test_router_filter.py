"""Test the unchanged gateway's fresh-selection filtering with synthetic metadata."""
import asyncio
import sys
import importlib.util
from pathlib import Path
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).parent
sys.path.insert(0,str(ROOT.parents[2] / "tools/delivery/gateway"))
spec = importlib.util.spec_from_file_location("fixture_quota", ROOT.parents[2] / "tools/delivery/gateway/quota.py")
quota = importlib.util.module_from_spec(spec)
spec.loader.exec_module(quota)

async def main():
    plan = "openai/responses/plan-fixture"
    direct = "direct:openai/responses/direct-fixture"
    endpoint = "http://127.0.0.1:19876/v1/"
    router = quota.SharedAllowance()
    router.plan_key = "fixture-only"
    router.api_key = "fixture-only"
    router.discover = AsyncMock()
    router.ready_routes = lambda: {plan, direct}
    held = False
    observed = []
    async def metadata(check, url, key):
        observed.append(check.__name__)
        if check is quota.subscription:
            return False if held else {plan: 4096}
        assert check is quota.direct
        return {direct: 4096}
    router.current = metadata
    deployments = [
        {"litellm_params": {"model": plan, "api_base": endpoint}},
        {"litellm_params": {"model": direct.removeprefix("direct:"), "api_base": quota.DIRECT_URL}},
    ]
    with patch.dict("os.environ", {"UIF_PLAN_URL": endpoint}), \
         patch.object(quota, "workers_held", return_value=False), \
         patch.object(quota, "direct_cooling", new=AsyncMock(return_value=False)):
        await router.async_pre_call_hook(None, None, {"model": "uif-tools"}, None)
        assert await router.async_filter_deployments("uif-tools", deployments) == deployments
        held = True
        await router.async_pre_call_hook(None, None, {"model": "uif-tools"}, None)
        assert await router.async_filter_deployments("uif-tools", deployments) == deployments[1:]
        assert observed == ["subscription", "direct", "subscription", "direct"]
    print("Fresh shared-pool selection excludes held subscription and retains independent direct deployment")

    # Free bindings are discovered for every selection, not only when this
    # callback instance is constructed.  An unavailable paid plan and one
    # failing free provider cannot hide a distinct, currently entitled route.
    free = "external:zai/glm-4.7-flash"
    bindings = {"groq": "gone-binding", "zai": "current-binding"}
    router = quota.SharedAllowance()
    router.plan_key = "fixture-only"
    router.ready_routes = lambda: {free}
    router.external_qualified[free] = router.external_key_id("current-binding")
    router.discover = AsyncMock()
    probes = []
    async def unavailable_subscription(check, url, key):
        assert check is quota.subscription
        raise RuntimeError("synthetic unavailable subscription")
    async def external_metadata(provider, key):
        probes.append((provider, key))
        if provider == "groq":
            raise RuntimeError("synthetic provider failure")
        assert provider == "zai"
        return {free: 128000}
    router.current = unavailable_subscription
    router.external_current = external_metadata
    deployment = {"litellm_params": {"model": "zai/glm-4.7-flash",
                                        "api_base": quota.external.BASES["zai"]}}
    with patch.dict("os.environ", {"UIF_PLAN_URL": endpoint}, clear=True), \
         patch.object(quota.external, "load_key", side_effect=lambda provider: bindings.get(provider, "")), \
         patch.object(quota, "workers_held", return_value=False):
        assert await router.availability() == {free}
        assert router.external_keys == bindings
        bindings.pop("groq")
        assert await router.availability() == {free}
        assert router.external_keys == {"zai": "current-binding"}
        assert probes == [("groq", "gone-binding"), ("zai", "current-binding"),
                          ("zai", "current-binding")]
        router.selection.set({free})
        bindings["zai"] = "rotated-binding"
        assert await router.async_filter_deployments("uif-tools", [deployment]) == []
        assert await router.availability() == set()
        router.external_qualified[free] = router.external_key_id("rotated-binding")
        assert await router.availability() == {free}
    print("Current independent free entitlement survives unavailable paid and sibling provider probes")

asyncio.run(main())
