"""RDF 1.1 and SHACL Core, forward multiplicity only. No inference or remote contexts."""
from rdflib import Graph, Namespace, Literal, URIRef, RDF, SH
import pyshacl, rdflib, sys, hashlib, json
from collections import Counter
from pathlib import Path
from urllib.parse import quote
if not __debug__: raise ValueError('assertions disabled')
raw=Path('../../specification/rc4.2-proposed-catalogue.json').read_bytes()
assert hashlib.sha1(b'blob %d\0'%len(raw)+raw).hexdigest()=='5536de6da12f7cb0d86d8ce1dbf2e33ea11dd3e0'
c=json.loads(raw)
ns=Namespace('urn:example:rc42:')
def iri(*args): return ns[':'.join(quote(str(x),safe='') for x in args)]
shapes=Graph()
keys={}
def triple(g,s,p,o):g.add((s,p,o))
for f in c['fields']:
 r,n,m=f['record'],f['field'],f['forward']
 lo,hi={'1':(1,1),'0..1':(0,1),'1..*':(1,None),'0..*':(0,None)}[m]
 shape,prop,path=iri('node',r),iri('slot',r,n),iri('field',r,n)
 assert prop not in keys
 keys[prop]=(r,n,path,lo,hi)
 for a,p,b in [(shape,RDF.type,SH.NodeShape),(shape,SH.targetNode,iri('focus',r)),(shape,SH.property,prop),
               (prop,SH.path,path),(prop,SH.minCount,Literal(lo)),(prop,SH.nodeKind,SH.IRI)]:
  triple(shapes,a,p,b)
 if hi is not None: triple(shapes,prop,SH.maxCount,Literal(hi))
assert len(keys)==656
nt=''.join(sorted(shapes.serialize(format='nt').splitlines(keepends=True)))
# Decode the graph independently of storage order and original field array order.
sg=Graph().parse(data=nt,format='nt')
def one(g,s,p):return g.value(s,p,any=False)
recovered={}
for shape,prop in sg.subject_objects(SH.property):
 r=str(one(sg,shape,SH.targetNode)).split(':')[-1]
 path=one(sg,prop,SH.path)
 _,_,_,_,record,n=str(path).split(':')
 assert r==record and prop==iri('slot',r,n) and one(sg,prop,SH.nodeKind)==SH.IRI
 low=int(one(sg,prop,SH.minCount))
 high=one(sg,prop,SH.maxCount)
 recovered[prop]=(r,n,path,low,int(high) if high is not None else None)
assert keys==recovered
tests=[]
for count in [0,1,2]:
 g=Graph()
 expected=set()
 for f in c['fields']:
  r,n=f['record'],f['field']
  for i in range(count):
   occ=iri('occ',r,n,i)
   triple(g,iri('focus',r),iri('field',r,n),occ)
   triple(g,occ,iri('payload'),iri('samePayload'))
  if (count==0 and f['forward'].startswith('1')) or (count>1 and f['forward'].endswith('1')):
   expected.add((iri('focus',r),iri('field',r,n),SH.MinCountConstraintComponent if count==0 else SH.MaxCountConstraintComponent))
 ok,report,_=pyshacl.validate(g,shacl_graph=sg,inference='none',advanced=False,abort_on_first=False)
 got=[(one(report,j,SH.focusNode),one(report,j,SH.resultPath),one(report,j,SH.sourceConstraintComponent)) for j in report.subjects(RDF.type,SH.ValidationResult)]
 assert len(got)==len(expected) and set(got)==expected and ok==(not expected)
 tests.append(dict(occurrences=count,fields=len(keys),violations=len(got),matches=True))
# Repeated equal payloads collapse as direct arcs, but keyed occurrences remain two.
bad=Graph()
for _ in range(2): triple(bad,iri('a'),iri('p'),iri('x'))
assert len(bad)==1
if len(sys.argv)>1:Path(sys.argv[1]).write_text(nt)
print(json.dumps(dict(rdflib=rdflib.__version__,pyshacl=pyshacl.__version__,fieldShapes=len(keys),tests=tests,
 scope='Forward bounds over supplied keyed occurrence IRIs at one selected cut only. No proof of population completeness, ownership, payload validation, order, distinct-count unit, inverse anchors or normative semantics.',
 collapsedDirectArcs=len(bad),shapeSHA256=hashlib.sha256(nt.encode()).hexdigest()),indent=2))
