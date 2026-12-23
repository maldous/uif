import os,json,pathlib,subprocess,sys
p=pathlib.Path('/tmp/home/.config/opencode');p.mkdir(parents=True,exist_ok=True)
conf={'enabled_providers':['pool'],'model':'pool/uif-tools','autoupdate':False,'share':'disabled','provider':{'pool':{'npm':'@ai-sdk/openai-compatible','name':'UIF mock','options':{'baseURL':'http://127.0.0.1:19879/v1','apiKey':'fixture-only','headers':{'x-uif-run-id':'{env:ITERVOX_ROUTE_RUN_ID}','x-uif-issue-id':'{env:ITERVOX_ROUTE_ISSUE_ID}'}},'models':{'uif-tools':{'name':'uif-tools','limit':{'context':262144,'output':8192}}}}},'permission':{'*':'deny'},'plugins':['-opencode.tools','-opencode.tool.skill']}
(p/'opencode.json').write_text(json.dumps(conf))
env=dict(PATH='/usr/bin:/bin',HOME='/tmp/home',LANG='C.UTF-8',ITERVOX_ROUTE_RUN_ID=sys.argv[1],ITERVOX_ROUTE_ISSUE_ID=sys.argv[2],OPENCODE_DISABLE_PROJECT_CONFIG='1',OPENCODE_DISABLE_AUTOUPDATE='1',OPENCODE_DISABLE_MODELS_FETCH='1')
try:
 r=subprocess.run(['/opencode','run','--standalone','--format','json','--model','pool/uif-tools','Fixture; no tools.'],env=env,cwd='/tmp',text=True,capture_output=True,timeout=30)
except subprocess.TimeoutExpired as e:
 pathlib.Path('/fixture/'+sys.argv[3]+'.jsonl').write_bytes(e.stdout or b'');raise
pathlib.Path('/fixture/'+sys.argv[3]+'.jsonl').write_text(r.stdout)
print('returncode',r.returncode)
