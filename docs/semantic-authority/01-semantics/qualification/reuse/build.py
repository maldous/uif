"""Generate the normalized register from immutable sources, proofs and tests."""
from pathlib import Path
import sys, json, hashlib, subprocess, collections as co, re, gzip, csv
import code_inventory
if not __debug__: raise RuntimeError('assertions must be enabled')
out=Path(sys.argv[1]).resolve()
root=Path('../../../../..').resolve()
def read(p):return json.loads(Path(p).read_bytes())
def dump(name,data):
 b=(json.dumps(data,ensure_ascii=False,sort_keys=True,separators=(',',':'))+'\n').encode()
 (out/name).write_bytes(gzip.compress(b,mtime=0) if name.endswith('.gz') else b)
def sha(b):return hashlib.sha256(b).hexdigest()
def blob(b):return hashlib.sha1(b'blob %d\0'%len(b)+b).hexdigest()
def execute(name,*args):
 b=subprocess.check_output([sys.executable,name+'.py',*args])
 v=json.loads(b)
 (out/(name+'.json')).write_bytes(b)
 return v
def index(rows,k):
 d={x[k]:x for x in rows}
 assert len(d)==len(rows),(k,len(d),len(rows))
 return d
manifest=Path('tree.tsv')
assert sha(manifest.read_bytes())=='26577a5679af907239bca8e6a5b57d9eb0cefdb35f09dc45175290ca528a0b40'
paths=[]
for s,n,p in code_inventory.read_tree(root,manifest):
 live=p.startswith(code_inventory.PREFIX)
 if live:
  b=(root/p).read_bytes()
  assert len(b)==n and blob(b)==s,p
 paths.append([p,s,n,'programme' if live else 'outside semantic tree and named workflows. No content-level exclusion proof'])
paths_manifest=paths
assert len(paths_manifest)==1145
dump('scope.json.gz',paths)
anchors=code_inventory.inventory(root,manifest)
assert not anchors['missing'] and not anchors['mismatches']
dump('code.json.gz',anchors)
cat='../../specification/rc4.2-proposed-catalogue.json'
c=read(cat)
candidate=blob(Path(cat).read_bytes())
o=read('../rc4.2-obligation-disposition.json')
e=read('../e67-normative-coverage-register.json')
ndr=read('../organisational-discovery/discovery-register.json')
assert candidate==e['catalogueBlob']==o['candidateBlob']==ndr['catalogueBlob']=='5536de6da12f7cb0d86d8ce1dbf2e33ea11dd3e0'
contracts=index(c['contracts'],'id')
req=index(c['requirements'],'id')
w=index(o['warrants'],'id')
assert req.keys()==w.keys()==index(e['requirements'],'id').keys()
assert contracts.keys()==index(e['contracts'],'id').keys()
fams=index(c['families'],'name')
prims=index(c['primitives'],'name')
struct=index(c['structures'],'name')
assert prims.keys()==struct.keys()
fields={x['record']+'.'+x['field']:x for x in c['fields']}
assert len(fields)==len(c['fields']) and set(fams)=={x['record'] for x in fields.values()}
assert {f for f,v in fields.items() if v['resolution']!='—'}=={v[0] for v in c['referencePolicies']}
for row in c['referencePolicies']:
 f=fields[row[0]]
 assert (row[1]==f['target']) or f['target']=='TypedReference'
 assert [f[k] for k in ['forward','inverse']]==row[2:4],row
op=index(c['operatorSignatures'],'code')
assert sorted(x.strip() for r in c['operators'] for x in r['name'].split('/'))==sorted(op)==sorted(index(e['operators'],'code'))
sources=co.defaultdict(list)
for group in ['business','process','logic','governance']:
 for k,v in index(read(group+'.json'),'id').items():
  assert set(v)==set('id edition status url clause semantics relevance limitation'.split()) and v['url'].startswith('http')
  sources[k].append(dict(v,key=group+'/'+k))
cm=index(read('contract_map.json'),'id')
om=index(read('operators.json'),'code')
pm=index(read('parents.json'),'id')
assert pm.keys()==req.keys()
assert cm.keys()==contracts.keys() and om.keys()==op.keys()
for m in [*cm.values(),*om.values(),*pm.values()]:
 assert all(m[k] for k in ['sources','forward','reverse','residual','challenge']) and set(m['sources'])<=sources.keys()
dump('research.json',sources)
sc=execute('scenarios')
assert len(index(sc,'id'))==17
for x in sc:
 assert set(x['contracts'])<=contracts.keys() and set(x['standards'])<=sources.keys() and set(x['ndr'])<=index(ndr['rows'],'id').keys()
for file in ['governance_check','lifecycle']:execute(file)
execute('check_integration','Integration.lean')
for file in ['composition','policy']:execute(file,cat)
execute('graph',str(out/'shapes.nt'))
# Direct warrant anchors, catalogue pointers and candidate neighbourhoods are distinct.
direct=co.defaultdict(set)
for k,v in req.items():
 for target in v['direct'].split(';'):direct[target].add(k)
for k,v in w.items():
 for a in v['carrierResult']['checks']:direct[a['key']].add(k)
discovery=co.defaultdict(set)
for r in ndr['rows']:
 for t in r['families']+r['fields']:discovery[t].add(r['id'])
mapping={
 'identity':('MOF|UML|OntoClean','Model the named declaration or type with a scoped key. Retain declared ancestry.','Read the keyed declaration, preserving namespace, kind and revision.','No implicit co-reference by matching labels.'),
 'knowledge':('SBVR|RDF|OWL','Translate each subject and assertion to a keyed fact with separate context and polarity.','Regroup by occurrence and context before interpreting predicates.','Open entailment cannot license closed absence.'),
 'authority':('XACML|ABAC|Formal delegation models','Model grant scope, policy and validity as separate predicates over actor, action and cut.','Reconstruct grant and policy witnesses, preserving lineage.','A decision value loses grant provenance.'),
 'behaviour':('Labelled transition systems|SCXML state machines|DMN','Represent guarded labelled edges with subject and view parameters.','Recover separately keyed states, guards and transitions.','A trace need not determine the complete transition relation.'),
 'execution':('TLA+|ISO 18629-11 PSL|PROV-DM','Distinguish a requested operation, its occurrences and observed effects by separate keys.','Join on exact keys while retaining failed attempts and observation time.','Trace equality can hide authorisation or compensation differences.'),
 'assurance':('SACM|GSN|PROV-DM','Separate the claim, evidence link, polarity, evaluation and warrant.','Reconstruct argument graph by keyed links and explicit premise populations.','A graph edge does not prove a warrant.'),
 'realisation':('SysML|ISO/IEC/IEEE 15288|ISO/IEC/IEEE 42010','Bind specification and realisation by an explicit keyed correspondence.','Retain both versions and the observation relation.','Structural alignment does not imply behavioural refinement.'),
 'provenance':('PROV-DM|PROV-CONSTRAINTS|W3C Data Integrity','Record entity, activity, attribution and evidence identifiers separately.','Reconstruct events and links by qualified key.','Provenance does not establish authenticity.'),
 'slot':('SHACL|RDF|Relational algebra','Map (owner,key,index?,payload) to a distinct occurrence node per semantic count unit. Encode forward lower and upper bounds as sh:minCount and sh:maxCount.','Group by owner and key. Restore explicit positions for lists and payload equality for sets.','Requires trustworthy complete anchors, injective count units and validation of order, identity, inverse population and time.'),
 'data':('Type theory|KerML|OCL','Interpret as an atomic sort, labelled product or tagged sum with separate invariant predicates.','Decode by declared sort and tag. Check fields and invariants before erasing derived values.','Recursive well-foundedness, equality and exact admissibility need independent proofs.'),
 'enum':('UML|OWL|SHACL','Use a finite disjoint sum with an injective code per literal and closed membership check.','Recover the literal by inverse code within its own declaring sort.','OWL alone does not force distinct names. Declaration and derived-result populations may differ.'),
 'ref':('Relational algebra|SHACL|OWL-Time','Join source occurrences to exact or baseline-selected target keys and group by anchor and segment.','Retain revision, selection cut, owner direction and count unit alongside the join.','An inner join hides absent targets. Outer anchors and retention rules need explicit verification.'),
 'lifecycle':('DMN|SCXML state machines|Dunn–Belnap FOUR','For each completion apply conflict detection then the ordered table. Return the common value or uncertainty.','Keep the original input vector. The final label alone has no inverse.','Adjudicate the incompatible-completion convention. No transition reachability claim.'),
 'argument':('SACM|GSN|Model theory','Represent an entailment as a sequent with explicit domain, premises and conclusion.','Retain scope, countermodel query and evidence identifiers.','Evidence of satisfiability alone does not discharge entailment.'),
 'operator':('Type theory|OCL|SMT-LIB','Use typed functions over explicit status and domain carriers.','Recover the named operator, argument order and exact signature.','Preservation of each status branch and composition remains open.')}
for k,(s,a,b,g) in mapping.items():assert set(s.split('|'))<=sources.keys(),k
dump('profiles.json',{k:dict(sources=s.split('|'),forward=a,reverse=b,residual=g) for k,(s,a,b,g) in mapping.items()})
rows=[]
def add(kind,key,pointer,text,profile,cs=(),anchors=(),specific=None):
 tags=sorted(set(cs))
 assert set(tags)<=contracts.keys(),(kind,key,tags)
 roots=sorted(set().union(*(direct[t] for t in anchors)))
 nd=sorted(set().union(*(discovery[t] for t in anchors)))
 scenarios=[s['id'] for s in sc if set(s['contracts'])&set(tags) or set(s['ndr'])&set(nd)]
 rows.append(dict(id=kind+'/'+key,source=pointer,meaning=text,profile=profile,contracts=tags,carrierOrWarrant=roots,discovery=nd,scenarioCandidates=scenarios,comparison=specific,disposition='Unresolved',proof=[],limitation='No full independent semantic and business warrant. Links are candidates.'))
def tags(x):return re.findall(r'C\d\d',x)
def h(s):return sha(s.encode())[:16]
def family(n):return fams[n]['package'].split('.')[-1]
def types(n):
 d={'WriteIntent':[42],'RuleDependency':[48],'LogicalSupport':[18,48],'TemporalView':[44],'DisclosureFrame':[51],'TypedReference':[20,34],'ProofScope':[25,37],'DimensionVector':[43],'DimensionPower':[43],'Quantity':[43],'EvaluationFrame':[30,47],'AssuranceSubjectKey':[45],'ReferencePathSegment':[46],'ReferenceOccurrence':[46],'Expression':[29,30,31],'ScopedIdentity':[34],'ReplayResult':[42]}
 return ['C03','C28']+['C%02d'%i for i in d.get(n,[])]
# One row per named declaration at the stated granularity. Top-level
# duplicates are linked rather than becoming artificial new constructs.
refs={}
for n,d in fams.items():
 add('family',n,'/families/'+str(c['families'].index(d)),d['meaning'],family(n),tags(d['contracts']),[n])
for i,f in enumerate(c['fields']):
 n=f['record']; k=n+'.'+f['field']; ptr='/fields/'+str(i)
 extra={'Policy':['C38','C47'],'PolicyRule':['C38','C47'],'Principal':['C21'],'RoleDefinition':['C06','C20','C21'],'RoleBinding':['C06','C20','C21'],'TypeDefinition':['C21','C28','C32'],'Projection':['C51'],'Mutation':['C42'],'Verification':['C49','C50'],'EvidenceApplicability':['C50'],'CoverageAttestation':['C45']}.get(n,[])
 cs=tags(f['contracts'])+extra
 add('field',k,ptr,f['meaning'],'slot',cs,[k,n])
 rows[-1].update(target=f['target'],bounds=f['forward'],collection=f['collection'],proof=['Bounds.boundsIff','Bounds.occurrenceCount','graph.json'],scope='forward count only')
 for t in f['target'].split('/'):
  if '/' in f['target']:add('union',k+'/'+t,ptr+'/target','Allowed alternative '+t,'ref',cs,[k,n,t])
for i,a in enumerate(c['referencePolicies']):
 key=a[0]
 assert a[1]==fields[key]['target'] or fields[key]['target']=='TypedReference'
 add('reference',key,'/referencePolicies/'+str(i),'Resolve '+key+' to '+a[1]+' using '+a[5],'ref',['C04','C05','C20'],[key,key.split('.')[0]])
for i,d in enumerate(c['structures']):
 n=d['name']; ptr='/structures/'+str(i)
 add('sort',n,ptr,d['meaning'],'data',types(n),[n])
 rows[-1]['aliasSource']='/primitives/'+str(c['primitives'].index(prims[n]))
 for j,f in enumerate(d['components']):
  k=n+'.'+f['field']
  add('component',k,ptr+'/components/'+str(j),f['meaning'],'ref' if f['resolution']=='exact revision' else 'data',types(n),[n,k])
 for j,t in enumerate(d['invariants']):
  add('invariant',n+'/'+h(t),ptr+'/invariants/'+str(j),t,'data',types(n),[n])
enums=co.defaultdict(list)
for i,d in enumerate(c['enumerations']):
 n=d['name']
 enums[n].append('/enumerations/'+str(i))
 cs={'CombiningPolicy':['C38','C47'],'TruthSupport':['C18'],'RuleDependencyKind':['C48'],'ValueStatus':['C03','C31']}.get(n,['C03','C28'])
 add('literal',n+'.'+d['value'],enums[n][-1],d['meaning'],'enum',cs,[n,d['binding']])
for n,ps in enums.items():
 add('enumeration',n,ps,'Closed member set of '+n,'enum',['C03','C28'],[n])
for i,x in enumerate(c['templates']):
 add('template',x[0],'/templates/'+str(i),x[1]+' — '+x[3],'lifecycle',['C07','C19','C23','C39'],[x[0]])
for i,x in enumerate(c['lifecycleRules']):
 k=x['template'];p='/lifecycleRules/'+str(i)
 add('classifier',k,p,'Complete input classification for '+k,'lifecycle',['C19','C39'],[k])
 rows[-1]['proof']=['lifecycle.json']
 for child in ['inputs','incompatible','ordered']:
  for j,v in enumerate(x[child]):
   label=v if isinstance(v,str) else '/'.join(v)
   add(child,k+'/'+label,p+'/'+child+'/'+str(j),child+' '+label,'lifecycle',['C39'],[k])
for i,x in enumerate(c['justificationRules']):
 k=x['conclusion'];ptr='/justificationRules/'+str(i)
 add('rule',k,ptr,'Required support for '+k,'argument',['C17','C36','C45'],k.split('/'))
 for j,v in enumerate(x['premises']):add('premise',k+'/'+h(v),ptr+'/premises/'+str(j),v,'argument',['C17','C36'],k.split('/'))
extraOps={}
for labels,nums in [('supportNot supportAnd supportOr supportExists supportForall qualifies liftKnown supports',[18,40,48]),('add sub mul div lt le gt ge',[35,43]),('lookup',[20,34,44]),('policyDecision',[8,38,44,47]),('feature',[32,41]),('makeProposition',[6,28]),('hasCapability',[8,21])]:
 for lab in labels.split():extraOps[lab]=['C%02d'%i for i in nums]
for i,d in enumerate(c['operatorSignatures']):
 k=d['code']
 add('operator',k,'/operatorSignatures/'+str(i),d['interpretation'],'operator',['C29','C30','C31']+tags(om[k]['residual'])+extraOps.get(k,[]),['Expression'],k)
 rows[-1]['aliasSource']=next('/operators/'+str(j) for j,v in enumerate(c['operators']) if k in v['name'].split(' / '))
 rows[-1]['previousPartial']=index(e['operators'],'code')[k]['scopedRelatedModules']
for i,d in enumerate(c['contracts']):
 k=d['id']
 add('contract',k,'/contracts/'+str(i),d['subject'],'argument',[k],[],k)
 rows[-1]['explicitPriorWarrantLinks']=[n for n,v in w.items() if k in v['requiredContracts']]
for i,d in enumerate(c['requirements']):
 k=d['id']
 add('requirement',k,'/requirements/'+str(i),w[k]['exactParentClaim'],'argument',w[k]['requiredContracts'],d['direct'].split(';'))
 rows[-1].update(requirement=k,comparison=k)
# Preserve every catalogue leaf and its value without pretending prose is atomic.
def leaves(x,p=''):
 if type(x) in (list,dict) and x:
  for k,v in (enumerate(x) if type(x)==list else x.items()):
   yield from leaves(v,p+'/'+str(k).replace('~','~0').replace('/','~1'))
 else:yield [p,x]
leaf=list(leaves(c))
paths=dict(leaf)
assert len(paths)==len(leaf)
dump('catalogue-leaves.json.gz',leaf)
excluded={'source':'lineage','qualificationNotice':'candidate status','trace':'prior crosswalk','checks':'historical checks','prose':'older discovery','findings':'review observations','postQualificationFindings':'candidate change provenance','corrections':'correction decisions, no separate new declarations counted','deliveryChain':'project scopes'}
linked=co.defaultdict(list)
for r in rows:
 for p in ([r['source']] if isinstance(r['source'],str) else r['source'])+([r['aliasSource']] if 'aliasSource' in r else []):
  linked['/'.join(p.split('/')[:3])].append(r['id'])
reconcile=[]
for k,v in c.items():
 for i,x in (enumerate(v) if type(v)==list else [(None,v)]):
  p='/'+k+('' if i is None else '/'+str(i))
  assert linked[p] or k in excluded,p
  reconcile.append(dict(pointer=p,ids=linked[p],context=excluded.get(k),rawContext=x if k in excluded else None))
dump('reconciliation.json.gz',reconcile)
matrix=index(rows,'id')
# Decisions refer only to the named semantic coordinates. They do not authorise
# changes to signed source records. No blanket promotion of a whole contract.
def decide(r,code,proof,why,scope):
 matrix[r].update(disposition=code,proof=proof,justification=why,scope=scope,limitation='No implementation or integrated qualification. '+scope)
decide('sort/LogicalSupport','Adopt',['Four.leftInv','Four.rightInv','Four.preservation','Four.reflection','Four.losslessRequiresInjection'],'Use the FOUR carrier and both information bits. A Boolean cannot distinguish all observations.','Completed positive/negative support only. No change to designation or evaluation status.')
matrix['sort/LogicalSupport'].update(businessCandidate=['SEM-005'],route='TruthSupport notation in primitive definition',scenarioCandidates=['SC-17'],specific=dict(sources=['Dunn–Belnap FOUR'],forward='T↦10, B↦11, N↦00, F↦01. Connectives preserve the B4 tables.',reverse='10↦T, 11↦B, 00↦N, 01↦F.',challenge='A conflict is designated but does not qualify.',residual='External qualification and incomplete evaluation remain separate.'))
for n,pr,definition in [('WriteIntent.logicalId','writeRecovery','subject.logicalId'),('RuleDependency.negative','dependencyRecovery','kind = absence')]:
 decide('component/'+n,'Derive',['Reduction.'+pr,'Reduction.uniqueExpansion','Reduction.jointSat','Reduction.consequence','Reduction.rawCollision'],'No independent value to adopt. Profiling a stored duplicate adds a consistency check. Composition adds no independent information. Recover by '+definition+'.','Admissible tuples after equality checks. Preserve malformed-input rejection and original signed representation.')
 rr=matrix['component/'+n]
 rr.update(businessCandidate=['SEM-008' if n.startswith('Rule') else 'MUT-004'],route='Rule.dependencies' if n.startswith('Rule') else 'WriteIntent',specific=dict(sources=['Relational algebra','Model theory'],forward='Project to x after checking y = '+definition,reverse='Reconstruct (x,y) using y = '+definition,challenge='Two raw tuples differing only in y collide. Reject mismatches first.',residual='Signed or historical bytes and whole-record validity are outside the reduction.'))
for key,proof in {'C06':['Correlation','Nary','Participants'],'C05':['Bounds'],'C18':['Four','Integration.eligible','Integration.reflects'],'C21':['Participants'],'C38':['Business','policy.json','Integration.eligible'],'C39':['lifecycle.json'],'C42':['Reduction'],'C48':['Four','Reduction'],'C09':['GovernanceMappings.graphInverse','GovernanceMappings.tablesInverse','GovernanceMappings.polarityLoss','Integration.strictEligible','Integration.evidenceSeparation'],'C17':['GovernanceMappings.warrantTest'],'C25':['GovernanceMappings.warrantTest'],'C20':['Participants','Reduction.atomic']}.items():
 matrix['contract/'+key]['proof']=proof
proofs=read(out/'lean.json')
assert proofs['fresh']=='AllProofs'
modules=index(proofs['modules'],'module')
assert set(x.stem for p in (Path('.'),Path('../lean'),Path('../../../00-program/lean')) for x in p.glob('*.lean'))==set(modules)
for folder in (Path('.'),Path('../lean'),Path('../../../00-program/lean')):
 for file in folder.glob('*.lean'):assert sha(file.read_bytes())==modules[file.stem]['sha256']
for r in rows:
 for p in r['proof']:
  if p.endswith('.json'):assert (out/p).exists()
  else:
   parts=p.split('.'); m=modules[parts[0]]
   if len(parts)>1:assert parts[1] in m['declared'],p
# Independent syntactic navigation. For each declaration keep ONE shortest
# witness path to a parent anchor if present. Never infer normative responsibility.
graph=co.defaultdict(list)
for k,f in fields.items():
 graph[f['record']].append(k)
 graph[k].extend(f['target'].split('/'))
for n,d in struct.items():
 for f in d['components']:
  graph[n].append(n+'.'+f['field'])
  graph[n+'.'+f['field']].extend(f['target'].split('/'))
routes={}
queue=co.deque()
for k in sorted(req):
 for anchor in req[k]['direct'].split(';'):
  if anchor not in routes:
   routes[anchor]=[k,anchor]
   queue.append(anchor)
while queue:
 u=queue.popleft()
 for v in sorted(graph[u]):
  if v not in routes:
   routes[v]=routes[u]+[v]
   queue.append(v)
for r in rows:
 kind,n=r['id'].split('/',1)
 rootKey=n.split('/')[0]
 if kind=='literal':rootKey=rootKey.split('.')[0]
 if kind in ('inputs','ordered','incompatible','template','classifier'):rootKey=n.split('/')[0]
 if kind=='operator':rootKey='Expression'
 if rootKey in routes:r['shortestCarrierPath']=routes[rootKey]
 if kind=='field':
  f=fields[n]
  r['specific']=dict(sources=['SHACL','RDF','Relational algebra'],forward=f"Encode {n} as keyed occurrences of {f['target']} per owner. Bound {f['forward']}. Collection {f['collection']}.",reverse=f"Regroup on the exact {f['record']} revision. Restore {f['field']} with {f['collection']} semantics and verify {f['resolution']} resolution where applicable.",challenge='Two different owners share an equal payload. Counting payloads globally loses the per-owner distinction.',residual=f"Test inverse {f['inverse']}, {f['ownership']} and {f['scope']}. SHACL tests exercise forward count only.")
 if kind=='reference':
  a=next(x for x in c['referencePolicies'] if x[0]==n)
  r['specific']=dict(sources=['Relational algebra','SHACL','OWL-Time'],forward=f"Left join {n} to {a[1]} by {a[5]}. Count {a[6]}.",reverse=f"Group by exact source and target. Retain ownership {a[4]}, bounds {a[2]} and {a[3]}.",challenge='A missing edge can hide an applicable zero-edge anchor in an inner join.',residual='Verify anchors, validity and deletion. '+' / '.join(a[7:]))
 if kind=='literal':
  r['specific']=dict(sources=['UML','OWL','SHACL'],forward='Encode as distinct tagged literal '+n,reverse='Check exact declaring domain before decoding '+n,challenge='A duplicate label in a different domain is not the same literal.',residual='Prove membership and usage restriction at '+paths[r['source']+'/binding'])
 if kind=='component' and not r.get('specific'):
  q=next(x for x in struct[n.split('.')[0]]['components'] if x['field']==n.split('.')[1])
  r['specific']=dict(sources=['Type theory','KerML','OCL'],forward=f"Project {n} into a labelled component of {q['target']} with cardinality {q['multiplicity']}.",reverse=f"Restore {n} after tag and domain validation.",challenge='An inhabited component may still violate a cross-component constraint.',residual='Check parent invariants and '+q['retention'])
 if r.get('specific'):assert set(r['specific']['sources'])<=sources.keys()
 if r.get('businessCandidate'):k=r['businessCandidate'][0]
 elif kind=='requirement':k=n
 elif r.get('shortestCarrierPath'):k=r['shortestCarrierPath'][0]
 elif r.get('explicitPriorWarrantLinks'):k=r['explicitPriorWarrantLinks'][0]
 else:k=None
 if k:r.update(processCandidate=pm[k]['process'],objectiveCandidate=pm[k]['objective'],illustrativeParent=k)

dump('matrix.json.gz',rows)
tests=[]
for entry in o['contracts']:
 k=entry['id']
 assert contracts[k]['contract']==entry['exactNormativeText']
 for t in entry['classReviews']:
  tests.append(dict(id=k+'/'+t['classId'],contract=k,meaning=contracts[k]['subject'],target=entry['formalizationTarget'],review=t,disposition='Unresolved'))
assert len(index(tests,'id'))==1530
dump('obligations.json.gz',tests)
dump('requirements.json.gz',[dict(w[k],comparison=pm[k],source=req[k],register=[r['id'] for r in rows if k in r['carrierOrWarrant']],disposition='Unresolved') for k in w])
dump('discovery.json.gz',[dict(x,scenarios=[s['id'] for s in sc if x['id'] in s['ndr']],standards=sorted({a for k in x['candidateContracts'] if k in cm for a in cm[k]['sources']}),acceptance='Not admitted') for x in ndr['rows']])
with (out/'matrix.csv').open('w',encoding='utf-8',newline='') as fh:
 cols=['id','meaning','source','contracts','carrierOrWarrant','shortestCarrierPath','illustrativeParent','processCandidate','objectiveCandidate','businessCandidate','route','scenarioCandidates','profile','sources','process','objective','forward','reverse','challenge','residual','scope','proof','disposition','justification','limitation']
 wr=csv.DictWriter(fh,fieldnames=cols,extrasaction='ignore')
 wr.writeheader()
 for r in rows:
  m=r.get('specific') or om.get(r['comparison']) or cm.get(r['comparison']) or pm.get(r['comparison'])
  if not m:
   s,a,b,g=mapping[r['profile']]
   m=dict(sources=s.split('|')+r.get('additionalSources',[]),forward=a,reverse=b,residual=g)
  wr.writerow({k:(' | '.join(v) if isinstance(v,list) else v) for k,v in dict(m,**r).items() if k in cols})
counts=co.Counter(r['disposition'] for r in rows)
hierarchy='Adopt Profile Compose Derive Extend Invent Eliminate Unresolved'.split()
status={k:dict(count=counts[k],percent=round(100*counts[k]/len(rows),5)) for k in hierarchy}
assert sum(v['count'] for v in status.values())==len(rows)
z=read(out/'legacy-z3.json')
assert set(z)=={p.name for p in Path('../z3/e67').glob('check*.py')} and len(z)==18
assert all(v['source']==sha((Path('../z3/e67')/k).read_bytes()) and v['result']['results'] for k,v in z.items())
assert len(rows)==2234 and len(leaf)==20574 and len(tests)==1530
assert all(x['actual'] in ('sat','unsat') and x['actual']==x['expected'] for x in read(out/'composition.json')['checks'])
assert len(read(out/'composition.json')['checks'])==51
checks=[a for file in z.values() for a in file['result']['results']]
assert len(checks)==786 and all(a['actual']==a['expected'] for a in checks)
stats=dict(revision=code_inventory.PIN,candidate=candidate,treeBlobs=len(paths_manifest),code=anchors['counts'],leaves=len(leaf),arrays=sum(len(v) for v in c.values() if type(v)==list),sourceGroups=co.Counter(x['context'] or 'mapped' for x in reconcile),inventory=len(rows),byKind=co.Counter(r['id'].split('/')[0] for r in rows),dispositions=status,research=sum(map(len,sources.values())),sourceLabels=len(sources),explicitWarrantContracts=len(set(k for x in w.values() for k in x['requiredContracts'])),candidateCarrierNeighbourhoods=sum(bool(x['carrierOrWarrant']) for x in rows),illustrativeParentCount=sum(bool(x.get("illustrativeParent")) for x in rows),scenarioLinks=sum(bool(x['scenarioCandidates']) for x in rows),lean=co.Counter(('smoke' if x['module']=='Smoke' else x['group']) for x in modules.values() for a in x['audits']),legacySolver=co.Counter(a['actual'] for a in checks),proofObligations=len(tests),claims=len(w),partial=sum(t['review']['disposition'].startswith('PARTIAL') for t in tests),scenarios=len(sc),examples=sum(len(x['cases']) for x in sc),ndrLinked=len(set(t for x in sc for t in x['ndr'])))
dump('summary.json',stats)
print(json.dumps(stats,indent=2))
