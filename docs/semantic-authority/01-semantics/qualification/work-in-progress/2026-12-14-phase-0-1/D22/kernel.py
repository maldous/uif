from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import subprocess,os,sys,shutil,graphlib,re,hashlib
counts={p.stem:len(re.findall(r"^#print axioms ",p.read_text(),re.M)) for p in sorted(Path('.').glob('*.lean')) if not p.name.startswith('Emit')}
assert all(counts.values())
w=Path(sys.argv[1]).resolve()
b=w/'kernel'
b.mkdir()
env=dict(os.environ,LEAN_PATH=str(b),LEAN_NUM_THREADS='2')
subprocess.run([sys.executable,'-B','get.py',b],check=True)
for f in ("evidence.csv","parents.csv","actions.csv","scope.csv","crosswalk.csv","Crosswalk.lean","catalogue.csv","links.csv","review.csv","findings.csv"):assert (b/f).read_bytes()==Path(f).read_bytes()
for m in counts:
    shutil.copy(m+'.lean',b)
mods={p.stem for p in b.glob('*.lean')}
order=graphlib.TopologicalSorter({m:[d for d in re.findall('^import (\\w+)',(b/(m+'.lean')).read_text(),re.M) if d in mods] for m in mods})
order.prepare()
def build(m):
    r=subprocess.run(['lean','-DwarningAsError=true','-o',m+'.olean',m+'.lean'],cwd=b,env=env,capture_output=True)
    (b/(m+'.log')).write_bytes(r.stdout+r.stderr)
    if r.returncode:raise ValueError(m,(r.stdout+r.stderr)[:900])
    return m
with ThreadPoolExecutor(6) as pool:
    while order.is_active():
        for m in pool.map(build,order.get_ready()):order.done(m)
pattern=r"^'([^']+)' (?:does not depend on any axioms|depends on axioms: \[([^\]]*)\])"
roots=[]
for m,n in counts.items():
    names=re.findall(pattern,(b/(m+'.log')).read_text(),re.M)
    assert len(names)==n,(m,len(names))
    roots.extend((m,x) for x,_ in names)
allnames=[n for m,n in roots]
assert len(set(allnames))==len(allnames)==sum(counts.values())
(w/'roots.tsv').write_text(''.join(m+'\t'+n+'\n' for m,n in roots))
(b/'Integrated.lean').write_text(''.join('import '+m+'\n' for m in counts)+''.join('#print axioms '+n+'\n' for n in allnames))
build('Integrated')
audit=(b/'Integrated.log').read_text()
names=re.findall(pattern,audit,re.M)
assert sorted(n for n,a in names)==sorted(allnames)
for n,a in names:assert set(a.split(', '))<={'','propext','Quot.sound','Classical.choice'},(n,a)
(w/'axioms.log').write_text(audit)

out=b/'graph.ndjson'
with out.open('wb') as f:
    subprocess.run(['leanexport','Integrated','--',*allnames,*'String.ofList String.toList Char.ofNat Char.toNat ByteArray.mk UInt8.ofNat Array.mk'.split()],env=env,cwd=b,check=True,stdout=f)
subprocess.run(['leanchecker','--from-export',out.name],env=env,cwd=b,check=True)
print(len(roots),'new named roots SHA-256',hashlib.sha256(out.read_bytes()).hexdigest())
