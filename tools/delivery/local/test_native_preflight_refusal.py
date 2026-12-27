import io,json,os,runpy,subprocess,sys
from pathlib import Path
from unittest.mock import patch,Mock
from contextlib import ExitStack
source=Path(__file__).resolve().with_name('opencode')
m=runpy.run_path(str(source));g=m['main'].__globals__
env={'ITERVOX_ROUTE_KEY':'uif','ITERVOX_MODEL_ROLE':'edit','ITERVOX_MODEL_TURN_TOKEN':'fixture-only','ITERVOX_MODEL_TURN_URL':'http://127.0.0.1:12345/api/v1/agent-actions/UIF-9/trusted-model-turn'}
work=Path('/tmp/fixture/issue/worktrees/UIF-9')
home=work.parent.parent/'agent-state/home'
class Refusal:
 def __init__(self,prompt,args,*,preflight_refusal=False):
  assert prompt==b'fixture prompt' and preflight_refusal and '--session' not in args
  self.called=True
 def __enter__(self):return self
 def __exit__(self,*a):return None
 def wait(self):return 0
for role,resume,expected in [('edit',False,1),('edit',True,0),('review',False,0)]:
 current=dict(env,ITERVOX_MODEL_ROLE=role)
 if role=='review': current.update(ITERVOX_MODEL_STAGE='review:r',ITERVOX_MODEL_ORIGINAL_RUN_ID='run-abc')
 argv=[str(source),'run','--format','json']+(['--session','ses_abc'] if resume else [])
 factory=Mock(side_effect=Refusal)
 with ExitStack() as stack:
  stack.enter_context(patch.dict(os.environ,current,clear=True));stack.enter_context(patch.object(sys,'argv',argv))
  stack.enter_context(patch.object(sys,'stdin',Mock(buffer=io.BytesIO(b'fixture prompt'))))
  stack.enter_context(patch.object(Path,'cwd',return_value=work));stack.enter_context(patch.object(Path,'home',return_value=home))
  # The preflight branch is exercised after a trusted enrolled route has
  # already been selected; no no-policy launch is admitted by the launcher.
  stack.enter_context(patch.dict(g,ROUTE={},native_workspace_parent=lambda:work.parent,shared_socket=lambda *a,**kw:'/tmp/fixture/socket',NativeModelTurn=factory))
  stack.enter_context(patch.object(subprocess,'run',side_effect=subprocess.CalledProcessError(1,'sha256sum')))
  try:g['main']()
  except subprocess.CalledProcessError:pass
  else:raise AssertionError("preflight unexpectedly succeeded")
  assert factory.call_count==expected,(role,resume, factory.call_count)
with patch.dict(os.environ,env,clear=True):
 v=m['NativeModelTurn'](b'fixture prompt',['run','--standalone','--format','json'],preflight_refusal=True)
 assert json.loads(v.body)=={'prompt':'fixture prompt','session':'','preflight_refusal':'trusted-launcher-pre-model-asset-check-refused'}
print("PASS exact preflight enum; original outer edit only, no resumed/reviewer proof, worker remains failed")
