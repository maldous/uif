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

asyncio.run(main())
