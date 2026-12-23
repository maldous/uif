"""Offline-only disposable native staged-history settlement adapter.
No real forge or tracker egress. See native scheduler fixture runbook.
"""
import json,hashlib,os,pathlib,subprocess,tempfile,threading,socketserver,http.server,runpy,sys,contextlib,io,copy,stat
from unittest.mock import patch
P=pathlib.Path(os.environ['FIXTURE_SOURCE']); H=pathlib.Path(__file__).parent
pubdir=P/'tools/delivery/protected-publisher'
sys.path.insert(0,str(pubdir))
from custody_receiver import Authority,Receiver
R=pathlib.Path(os.environ['FIXTURE_ROOT'])
if (not R.is_absolute() or R.resolve()!=R or not R.is_relative_to(pathlib.Path('/tmp'))
        or R.stat().st_uid!=os.getuid() or stat.S_IMODE(R.stat().st_mode)!=0o700
        or (R/'.uif-synthetic-fixture').read_text()!='offline native integration fixture\n'):
    raise SystemExit('disposable fixture root required')
svc=R/'service';assets=svc/'home/.local/share/uif/local-inference';reg=svc/'state/.itervox/repository-routes';src=R/'uif-remote';stage=assets/'outgoing.git'
history=json.loads((R/'history.json').read_text());run=next(r for r in history if r['Identifier']=='UIF-101' and r['Status']=='succeeded');intent=run['publicationPending'];route=run['repositoryRoute']['route']
uid=intent['issue_id'];identifier=run['Identifier'];branch=run['branchName'];runid=run['runID'];repo=route['clone_url'];team=route['team_id'];project=route['project_id'];base=intent['base'];head=intent['head']
assert uid=='00000000-0000-0000-0000-000000000001' and route['staging_url']==str(stage) and identifier=='UIF-101' and repo=='https://github.com/maldous/uif.git'
git_env={'HOME':str(R/'home'),'PATH':'/usr/bin:/bin','GIT_CONFIG_NOSYSTEM':'1','GIT_CONFIG_GLOBAL':'/dev/null','GIT_ALLOW_PROTOCOL':'file'}
def git(cwd,*args):return subprocess.check_output(['/usr/bin/git',*args],cwd=cwd,env=git_env,text=True).strip()
git(src,'config','user.name','Fixture');git(src,'config','user.email','fixture@example.invalid')
item=dict(ID=uid,Identifier=identifier,State='In Review',ProjectSlug='21558318e036',TeamKey='UIF',TeamID=team,ProjectID=project,RouteIdentityKnown=True,Title=run['Title'],Description='approved scope',BranchName=branch)
m=runpy.run_path(str(pubdir/'finish-document'));finish=m['finish']; globals_=finish.__globals__
affected=[];links=set();state='In Review';merge='c'*40;url='https://github.com/maldous/uif/pull/101'
def linear(query,**vs):
    assert vs['id']==uid
    if 'mutation' in query:
        assert vs['url']==url;affected.append('attach');links.add(url);return {'attachmentLinkGitHubPR':{'success':True}}
    return dict(viewer={'id':'owner'},issue={'creator':{'id':'owner'},'history':{'nodes':[],'pageInfo':{'hasNextPage':False}},'id':uid,'identifier':identifier,'team':{'key':'UIF','id':team},'project':{'slugId':'21558318e036','id':project},'archivedAt':None,'trashed':False,'title':run['Title'],'description':'approved scope','branchName':branch,'assignee':None,'delegate':None,'state':{'name':state},'attachments':{'nodes':[{'url':n} for n in links],'pageInfo':{'hasNextPage':False}},'children':{'nodes':[],'pageInfo':{'hasNextPage':False}},'inverseRelations':{'nodes':[],'pageInfo':{'hasNextPage':False}}})
def operator(endpoint,**kw):
    global state
    if endpoint=='state':return dict(paused=[],running=[],retrying=[])
    assert kw==dict(data={'state':'Done'},method='PATCH');affected.append('done');state='Done'
# Fixture forge implementation drives actual publish-document source, while external API/check receipt are synthetic.
import copy
remote=R/'forge.git';git(R,'init','--bare',str(remote));git(src,'push',str(remote),'develop')
pub=globals_['pub'];pglobals=pub['publish'].__globals__;actual=pglobals['run']
receipts=R/'forge-receipts';receipts.mkdir(mode=0o700)
public='feature/uif-101-'+head[:12];pr=None
def forge_run(*args,**kw):
    if args[0]=='git':
        argv=list(args)
        if len(argv)>2 and argv[1:3]==['-c','credential.helper=!gh auth git-credential']:
            del argv[1:3]
        argv=[str(remote) if v==repo else v for v in argv]
        assert all('https://' not in str(v) for v in argv),argv
        env=dict(git_env)
        if 'GIT_ALTERNATE_OBJECT_DIRECTORIES' in kw.get('env',{}):env['GIT_ALTERNATE_OBJECT_DIRECTORIES']=kw['env']['GIT_ALTERNATE_OBJECT_DIRECTORIES']
        if 'push' in argv:affected.append('push')
        return subprocess.run(argv,cwd=R,env=env,check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=30).stdout
    if args[0]=='gh':
        assert args[1:3]==('pr','checks');return b''
    assert args[0]==pglobals['READER'] and args[1] in ('before','after'),args
    assert args[2:]==('101',public,base,head,'-',intent['tree']),args
    if args[1]=='after':assert pr['state']=='closed' and git(remote,'rev-parse','refs/heads/develop')==merge
    return json.dumps(dict(pr=101,merge=merge,tree=intent['tree'],paths=['docs/first.md'],base=base,head=head)).encode()
def forge_api(endpoint,*args,**kw):
    global pr,merge
    full={'full_name':'maldous/uif'}
    if endpoint=='repos/maldous/uif':return dict(full,permissions={'push':True},delete_branch_on_merge=False)
    if endpoint=='user':return {'id':42}
    if endpoint.endswith('/develop'):return {'object':{'sha':base}}
    if endpoint=='repos/maldous/uif/pulls':
        if 'GET' in args:return [copy.deepcopy(pr)] if pr else []
        assert 'POST' in args and 'head='+public in args
        affected.append('create');pr=dict(number=101,node_id='PR_101',user={'id':42},state='open',draft=False,title='UIF-101 Update related files',body='Refs UIF-101',head=dict(sha=head,repo=full,ref=public),base=dict(sha=base,repo=full,ref='develop'));return copy.deepcopy(pr)
    if endpoint=='repos/maldous/uif/pulls/101':return copy.deepcopy(pr)
    if endpoint=='repos/maldous/uif/pulls/101/merge':
        assert 'PUT' in args and 'sha='+head in args
        affected.append('merge');git(src,'fetch',str(remote),public);git(src,'merge','--no-ff','-m','Fixture merge','FETCH_HEAD');merge=git(src,'rev-parse','HEAD');git(src,'push',str(remote),'develop');pr.update(state='closed',merged_at='fixture');return {'merged':True,'sha':merge}
    raise AssertionError(endpoint)
pglobals.update(run=forge_run,api=forge_api,RECEIPTS=receipts)
pub.update(run=forge_run,api=forge_api,RECEIPTS=receipts)
(R/'custody').mkdir(mode=0o700);a=Authority(R/'custody',clock=lambda:1,boot_id='test');rx=Receiver(a,a.acquire('fixture',eligible=True,ttl_seconds=10))
with patch.dict(globals_,svc=svc,state=reg.parent,pub=pub,latest=lambda:{identifier:run},read=lambda path:history if path==svc/'logs/history.json' else {'Issues':{uid:item}},pending=lambda _:False,operator=operator,linear=linear,index_settled=lambda *a,**k:None):
    binding=m['native_uif_binding'](item,run);assert m['native_uif_stage'](item,run,binding)==intent
    result=finish(branch,base,head,None,intent['tree'],event=(identifier,runid,uid,item['Description']),effect_receiver=rx)
assert state=='Done' and affected==['push','create','merge','attach','done'];print('COMPOSITION PASS',result,affected,R)
