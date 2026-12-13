"""Run from the reuse directory. Compile in a temporary directory. Save receipts in the supplied directory."""
from pathlib import Path
import subprocess as sp,hashlib,json,sys,re,os,shutil
out=Path(sys.argv[1]).resolve()
out.mkdir(exist_ok=True,parents=True)
if not __debug__:raise RuntimeError('must run with assertions')
def run(args,wd):
 p=sp.run(args,cwd=wd,stdout=sp.PIPE,stderr=sp.STDOUT,timeout=900,env=dict(os.environ,LEAN_NUM_THREADS='3'))
 if p.returncode:raise RuntimeError((args,p.stdout.decode()[-3200:]))
 return p.stdout
def save(name,rows):
 (out/name).write_text(json.dumps(rows,indent=2,sort_keys=True)+'\n')
def digest(b):return hashlib.sha256(b).hexdigest()
if 'z3' in sys.argv:
 data={}
 for f in sorted(Path('../z3/e67').glob('check*.py')):
  result=run([sys.executable,f.name],f.parent)
  j=json.loads(result)
  assert j['results'] and all(t['actual']==t['expected'] and t['actual'] in ['sat','unsat'] for t in j['results'])
  data[f.name]=dict(sha256=digest(result),source=digest(f.read_bytes()),result=j)
  print(f.name,digest(result),flush=True)
 save('legacy-z3.json',data)
if 'lean' in sys.argv:
 version=run(['lean','--version'],'.').decode().strip()
 assert '4.36.0' in version
 import tempfile,graphlib
 rows=[]
 with tempfile.TemporaryDirectory() as tmp:
  d=Path(tmp)
  os.environ['LEAN_PATH']=str(d)
  sources={}
  for folder in [Path('../../../00-program/lean'),Path('../lean'),Path('.')]:
   for f in sorted(folder.glob('*.lean')):
    assert f.stem not in sources
    sources[f.stem]=f
    shutil.copy(f,d/f.name)
  imports={k:set(re.findall(r'^import (\w+)',p.read_text(),re.M)) & set(sources) for k,p in sources.items()}
  for target in graphlib.TopologicalSorter(imports).static_order():
   src=sources[target].read_text()
   report=run(['lean','-DwarningAsError=true','-o',target+'.olean',target+'.lean'],d).decode()
   audits=re.findall(r"'([^']+)' (?:does not depend on any axioms|depends on axioms: \[([^\]]*)\])",report)
   decl=re.findall(r'^(?:private )?(?:theorem|lemma)\s+([^\s(:]+)',src,re.M)
   assert all(set(x.strip() for x in a.split(','))- {''} <= {'propext','Quot.sound','Classical.choice'} for _,a in audits),(target,audits)
   assert sorted(decl)==sorted(k.split('.')[-1] for k,_ in audits),(target,decl,audits)
   rows.append(dict(module=target,sha256=digest(src.encode()),audits=audits,declared=decl,group='new' if sources[target].parent==Path('.') else 'prior'))
   print(target,len(decl),len(audits),flush=True)
  (d/'AllProofs.lean').write_text(''.join('import '+t+'\n' for t in sorted(sources)))
  run(['lean','-DwarningAsError=true','-o','AllProofs.olean','AllProofs.lean'],d)
  print('Running fresh kernel replay on combined imports',flush=True)
  run(['leanchecker','--fresh','AllProofs'],d)
  save('lean.json',dict(version=version,modules=sorted(rows,key=lambda m:m['module']),fresh='AllProofs'))
