from pathlib import Path
import quota
from quota import SharedAllowance,subscription,direct
quota.DIRECT_URL='http://127.0.0.1:19880/v1/'
class Fixture(SharedAllowance):
    async def current(self,check,url,key):
        # Synthetic provider metadata only. Actual availability/filter hooks
        # remain unchanged and re-read the held plan account on each call.
        if check is subscription: return {} if Path('/fixture/hold.json').exists() else {'openai/responses/mock-plan':4096}
        if check is direct: return {'direct:openai/responses/mock-direct':4096} if Path('/fixture/enable-independent').exists() else {}
        return {}
    async def discover(self,available): return None
    def ready_routes(self):return {'openai/responses/mock-plan','direct:openai/responses/mock-direct'}
allowance=Fixture();allowance.plan_key='synthetic';allowance.api_key='synthetic'
