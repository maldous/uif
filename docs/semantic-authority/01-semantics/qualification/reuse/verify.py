"""Compare canonical receipts. Verify artifact presence, expected IDs and negative controls."""
import gzip,sys,hashlib,json,csv
from pathlib import Path
from collections import Counter
if not __debug__:raise RuntimeError('disabled assertions')
def content(p):return gzip.decompress(p.read_bytes()) if p.suffix=='.gz' else p.read_bytes()
def digest(p):return hashlib.sha256(content(p)).hexdigest()
def read(p):return json.loads(content(p))
def test(d):
 summary=read(d/'summary.json')
 matrix=read(d/'matrix.json.gz')
 assert len(matrix)==len({r['id'] for r in matrix})==2234
 assert Counter(r['disposition'] for r in matrix)=={'Adopt':1,'Derive':2,'Unresolved':2231}
 assert len({x['id'] for x in read(d/'proof-business.json.gz')})==670
 assert len(read(d/'requirements.json.gz'))==52
 assert len(read(d/'obligations.json.gz'))==1530
 assert len(read(d/'ledger.json')['qualification'])==13
 assert all(x['status']=='HOLD' for x in read(d/'ledger.json')['qualification'])
 assert summary['code']['files']==192 and summary['code']['nonblank']==21106
 assert len(read(d/'scenarios.json'))==17 and summary['examples']==71
 assert sum(summary['legacySolver'].values())==786
 assert len(read(d/'gaps.json'))==12
 assert sum(len(m['audits']) for m in read(d/'lean.json')['modules'])==671
 assert summary['lean']['new']==83
 assert not read(d/'necessity.json')['acceptedExtensions']
 assert not read(d/'necessity.json')['acceptedInventions']
 return {p.name:digest(p) for p in sorted(d.iterdir()) if p.is_file()}
def verify(actual,pinned):
 if actual.keys()!=pinned.keys():raise ValueError(str(actual.keys()^pinned.keys()))
 for k in actual:
  if actual[k]!=pinned[k]:raise ValueError('changed '+k)
d=Path(sys.argv[1])
pins=read(Path('expected.json'))
current=test(d)
verify(current,pins)
for bad in [{},dict(current,**{'matrix.json.gz':'altered'}),{k:v for k,v in current.items() if k!='lean.json'}]:
 try:verify(bad,pins)
 except ValueError:continue
 raise AssertionError('failed to reject mutation')
print('Verified',len(current),'outputs and rejected three receipt mutations. Acceptance HOLD.')
