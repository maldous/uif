"""Independent table/graph projection for the exact E51 finite interpretation.

Checks the exported interpretation against the original pinned SMT model via
an additional universal equivalence query. The graph is internal, not a
disclosure artifact. No claim that E51 models all semantic occurrences.
"""
import collections, copy, hashlib, json, pathlib, re, sys

out = pathlib.Path(sys.argv[1])
manifest = json.loads(pathlib.Path(sys.argv[2]).read_text())
catalogue = json.loads(pathlib.Path(sys.argv[3]).read_text())
m = json.loads((out/'model-witness.json').read_text())
sig = (out/'variant.sat.smt2').read_bytes()
assert hashlib.sha256(sig).hexdigest() == 'e271fac9160c649f7b1f9c2136535825525d81e0f38e83500bfc6344ec81c14b', 'not the E51 solver model'
fields={r['symbol']:r for r in manifest['relations']}
sorts={s['name']:s['symbol'] for s in manifest['sorts']}
assert set(m['domains'])==set(sorts) and set(m['slots'])==set(fields)
def canon(x): return json.dumps(x,sort_keys=True,separators=(',',':'),ensure_ascii=False)
def order(xs): return sorted(xs,key=canon)
def check_unique(xs): assert len({canon(x) for x in xs})==len(xs),'duplicate rows'
def target(name, raw):
    f=fields[name]
    if len(f['alternatives'])==1:
        n=f['alternatives'][0]; assert raw in m['domains'][n]
        return [n,raw]
    match=re.fullmatch(r'\(U_'+re.escape(name)+r'_(\d+) ([^ ()]+)\)',raw)
    assert match, ('bad union',name,raw)
    j=int(match[1]); assert j<len(f['alternatives'])
    n=f['alternatives'][j]; assert match[2] in m['domains'][n]
    return [n,match[2]]
def raw_target(name, typed):
    n,v=typed; f=fields[name]
    assert n in f['alternatives'] and v in m['domains'][n],('ill typed target',name,typed)
    return v if len(f['alternatives'])==1 else f'(U_{name}_{f["alternatives"].index(n)} {v})'
# Graph has a disjoint row tag for each sort member, slot occurrence,
# applicability/anchor truth, and selected frame/trust metadata.
g=[]
for n,values in m['domains'].items():
    check_unique(values)
    for v in values:g.append(['element',n,v])
for name,row in m['slots'].items():
    f=fields[name]; n=f['source']; src=m['domains'][n]
    for x,y in row['edges']:
        assert x in src
        g.append(['slot',name,n,x,*target(name,y)])
    for x in row['app']:
        assert x in src
        g.append(['app',name,n,x])
    for y in row.get('anchor',[]):
        g.append(['anchor',name,*target(name,y)])
    if 'anchor' in row: g.append(['anchorDeclared',name])
for r in m['records']:g.append(['record',r['kind'],r['carrier'],r])
for k,v in m['frame'].items():g.append(['frame',k,v])
for k,vs in m['trusted'].items():
    g.append(['trustedDeclared',k])
    for v in vs:g.append(['trusted',k,v])
for n,v in m['recordKinds'].items():g.append(['kind',n,v])
check_unique(g)
def decode(graph):
    check_unique(graph)
    d={'domains':{n:[] for n in sorts},'slots':{n:{'edges':[],'app':[]} for n in fields},
       'records':[],'frame':{},'trusted':{},'recordKinds':{}}
    declared=set()
    for row in graph:
        tag=row[0]
        if tag=='element':
            _,n,v=row; assert n in sorts;d['domains'][n].append(v)
        elif tag=='slot':
            _,name,n,x,t,y=row;assert name in fields and fields[name]['source']==n and x in m['domains'][n]
            d['slots'][name]['edges'].append([x,raw_target(name,[t,y])])
        elif tag=='app':
            _,name,n,x=row; assert fields[name]['source']==n and x in m['domains'][n]
            d['slots'][name]['app'].append(x)
        elif tag=='anchorDeclared':
            _,name=row; assert fields[name]['inverse'] is not None and name not in declared
            declared.add(name);d['slots'][name].setdefault('anchor',[])
        elif tag=='anchor':
            _,name,t,y=row; assert fields[name]['inverse'] is not None
            d['slots'][name].setdefault('anchor',[]).append(raw_target(name,[t,y]))
        elif tag=='record':
            _,n,x,r=row;assert n==r['kind'] and x==r['carrier'] and x in m['domains'][n]
            d['records'].append(r)
        elif tag=='frame':
            _,k,v=row;assert k not in d['frame'];d['frame'][k]=v
        elif tag=='trustedDeclared':
            _,k=row;d['trusted'].setdefault(k,[])
        elif tag=='trusted':
            _,k,v=row;d['trusted'].setdefault(k,[]).append(v)
        elif tag=='kind':
            _,n,v=row;assert n not in d['recordKinds'];d['recordKinds'][n]=v
        else:raise AssertionError(('unrecognised row tag',tag))
    assert declared=={n for n,f in fields.items() if f['inverse'] is not None}
    return d
def normalize(d):
    return {'domains':{k:order(v) for k,v in d['domains'].items()},
      'slots':{k:{a:order(b) for a,b in v.items()} for k,v in d['slots'].items()},
      'records':order(d['records']),'frame':d['frame'],
      'trusted':{k:order(v) for k,v in d['trusted'].items()},'recordKinds':d['recordKinds']}
expected={k:m[k] for k in ('domains','slots','records','frame','trusted','recordKinds')}
def exact(graph):
    d=decode(graph)
    assert normalize(d)==normalize(expected),'projection mismatch'
    return d
d=exact(g)
exact(list(reversed(g)))
# Validate identity/resolution independently using actual typed reference slot values,
# not the expected target from the fixture.
def edges(name,x):
    return [b for a,b in d['slots'][name]['edges'] if a==x]
def one(name,x):
    a=edges(name,x); assert len(a)==1,(name,x,a); return a[0]
def active(r):
    f=d['frame']
    return r['member'] and r['seq']<=f['watermark'] and r['recorded']<=f['knownAt'] and r['start']<=f['validAt']<r['end']
def resolve(t):
    base='C_TypedReference__'
    mode=one(base+'mode',t)
    if mode.endswith('__externalQualified'): return []
    ns=one(base+'namespace',t);kind=one(base+'kind',t);lid=one(base+'logicalId',t)
    matches=[r for r in d['records'] if r['namespace']==ns and d['recordKinds'][r['kind']]==kind and r['logical']==lid]
    if mode.endswith('__exactRevision'):
        return [r for r in matches if r['edition']==one(base+'revisionId',t)]
    assert mode.endswith('__logicalAtBaseline')
    f=d['frame']; assert one(base+'baseline',t)==f['baseline'] and one(base+'validAt',t)==f['instant'] and one(base+'knownAt',t)==f['instant']
    return [r for r in matches if active(r) and r['scope']==one(base+'partition',t)]
by_carrier={r['carrier']:r for r in d['records']}
assert len(by_carrier)==len(d['records'])
check_unique([[r['namespace'],r['kind'],r['logical'],r['edition']] for r in d['records']])
check_unique([[r['scope'],r['namespace'],r['kind'],r['logical']] for r in d['records'] if active(r)])
ref_results=[]
for ref in m['references']:
    got=resolve(ref['carrier'])
    carriers=[r['carrier'] for r in got]
    assert carriers==([] if ref['expectedCarrier'] is None else [ref['expectedCarrier']]),(ref,carriers)
    ref_results.append({'reference':ref['carrier'],'mode':ref['mode'],'resolved':carriers})
# Recompute the ownership union and direct scope links from decoded slot relations.
owner_edges=[]
for p in catalogue['referencePolicies']:
    if p[4]!='targetOwnsSource':continue
    name='R_'+p[0].replace('.','__'); row=d['slots'][name]; f=fields[name]
    for child,raw in row['edges']:
        if child not in row['app'] or not active(by_carrier[child]):continue
        _,owner=target(name,raw);cr=by_carrier[child];ow=by_carrier[owner]
        assert ow['rank']<cr['rank'] and ow['scope']==cr['scope']
        owner_edges.append((owner,child))
owner_map=collections.defaultdict(set)
for o,c in owner_edges:owner_map[c].add(o)
assert all(len(v)==1 for v in owner_map.values())
# Negative representation tests: remove/change/duplicate an actual typed row.
mutants=[]
def mutation(name, transform):
    x=copy.deepcopy(g); transform(x)
    try:exact(x)
    except (AssertionError,KeyError,ValueError,TypeError): rejected=True
    else:rejected=False
    assert rejected,name
    mutants.append(name)
mutation('omittedSlot',lambda x:x.pop(next(i for i,r in enumerate(x) if r[0]=='slot')))
mutation('duplicateRow',lambda x:x.append(x[0]))
mutation('unknownTag',lambda x:x.append(['untyped','x']))
mutation('omittedCarrier',lambda x:x.pop(next(i for i,r in enumerate(x) if r[0]=='element')))
mutation('omittedApplicability',lambda x:x.pop(next(i for i,r in enumerate(x) if r[0]=='app')))
mutation('omittedAnchor',lambda x:x.pop(next(i for i,r in enumerate(x) if r[0]=='anchor')))
mutation('changedRecordIdentity',lambda x:next(r for r in x if r[0]=='record')[3].update(edition='unrecognised'))
mutation('changedWatermark',lambda x:next(r for r in x if r[:2]==['frame','watermark']).__setitem__(2,9))
mutation('omittedTrustedSubject',lambda x:x.pop(next(i for i,r in enumerate(x) if r[:2]==['trusted','subjects'])))
# Solver correspondence, independently constructed from the decoded graph.
def disj(xs):return 'false' if not xs else xs[0] if len(xs)==1 else '(or '+' '.join(xs)+')'
def conj(xs):return 'true' if not xs else xs[0] if len(xs)==1 else '(and '+' '.join(xs)+')'
def eq(a,b):return f'(= {a} {b})'
def boolv(x):return 'true' if x else 'false'
def forall(args,b):return '(forall ('+' '.join(f'({x} {t})' for x,t in args)+') '+b+')'
checks=[]
for n,vs in d['domains'].items():
    checks.append(forall([('x',sorts[n])],disj([eq('x',v) for v in vs])))
    if len(vs)>1:checks.append('(distinct '+' '.join(vs)+')')
for name,row in d['slots'].items():
    f=fields[name];src=sorts[f['source']];dst=sorts[f['alternatives'][0]] if len(f['alternatives'])==1 else 'U_'+name
    checks.append(forall([('x',src),('y',dst)],eq(f'({name} x y)',disj([conj([eq('x',x),eq('y',y)]) for x,y in row['edges']]))))
    checks.append(forall([('x',src)],eq(f'(App_{name} x)',disj([eq('x',x) for x in row['app']]))))
    if 'anchor' in row:checks.append(forall([('y',dst)],eq(f'(Anchor_{name} y)',disj([eq('y',y) for y in row['anchor']]))))
for r in d['records']:
    tag=r['tag']
    for f,v in [('recordNamespaceOf',r['namespace']),('recordLogicalOf',r['logical']),('recordEditionOf',r['edition']),
                ('recordKindOf',d['recordKinds'][r['kind']]),('recordScope',r['scope']),('frameMember',boolv(r['member'])),
                ('recordSequence',str(r['seq'])),('recordKnown',str(r['recorded'])),('recordStart',str(r['start'])),
                ('recordEnd',str(r['end'])),('ownershipRank',str(r['rank'])),('frameActive',boolv(active(r)))]:
        checks.append(eq(f'({f} {tag})',v))
for key,fun in [('watermark','frameWatermark'),('knownAt','frameKnownAt'),('validAt','frameValidAt')]:
    checks.append(eq(fun,str(d['frame'][key])))
for r in ref_results:
    t=r['reference']; got=[by_carrier[x]['tag'] for x in r['resolved']]
    checks.append(forall([('x','CatalogRecord')],eq(f'(resolvesInternal {t} x)',disj([eq('x',v) for v in got]))))
checks.append(forall([('o','CatalogRecord'),('c','CatalogRecord')],eq('(catalogueOwns o c)',disj([conj([eq('o',by_carrier[o]['tag']),eq('c',by_carrier[c]['tag'])]) for o,c in owner_edges]))))
for key,sort_a,sort_b,fun in [('subjects','S_AdmissionProfile','S_AssuranceSubjectKey','trustedSubject'),('specs','S_AdmissionClaim','S_CriterionSpecification','trustedSpec')]:
    checks.append(forall([('x',sort_a),('y',sort_b)],eq(f'({fun} x y)',disj([conj([eq('x',a),eq('y',b)]) for a,b in d['trusted'][key]]))))
checks.append(forall([('x','S_ScopeAccess')],eq('(scopeAccessObserved x)',disj([eq('x',v) for v in d['trusted']['scopeAccessObserved']]))))
# The exact E51 SAT model is retained; prove there is no mismatch with graph data.
s=sig.decode()
assert s.endswith('(check-sat)\n')
query=s.removesuffix('(check-sat)\n')+'(assert (not '+conj(checks)+'))\n(check-sat)\n'
(out/'projection-equivalence.smt2').write_text(query)
# The original single negated conjunction timed out. Also export the same
# clauses as separate assertions over the original definitions alone.
# The separate verifier MUST negate each clause or group; asserting the
# clauses as assumptions is not a proof.
lines=s.splitlines()
definitions='\n'.join(line for line in lines if not line.startswith('(assert ') and line!='(check-sat)')+'\n'
assert all(not line.startswith('(assert ') for line in definitions.splitlines())
(out/'projection-clauses.smt2').write_text(definitions+'\n'.join('(assert '+c+')' for c in checks)+'\n')

(out/'typed-graph.json').write_text(json.dumps(order(g),indent=2)+'\n')
stats={'graphRows':len(g),'sorts':len(d['domains']),'slots':len(d['slots']),'anchors':sum('anchor' in x for x in d['slots'].values()),
       'recordElements':len(d['records']),'referenceResults':len(ref_results),'ownershipEdges':len(owner_edges),
       'solverCorrespondenceClauses':len(checks),'mutantsRejected':len(mutants)}
result={'stats':stats,'referenceResults':ref_results,'rejectedMutants':mutants,
        'e51SatSHA256':hashlib.sha256(sig).hexdigest(),'equivalenceQuerySHA256':hashlib.sha256(query.encode()).hexdigest(),
        'scope':'Exact finite internal E51 table/graph representation, metadata and reference/ownership results. Order-independent relational tables only. Original E51 occurrence order, bag multiplicity, primitive payload/domain semantics and full authority interpretation are not established; no actual external projection or disclosure claim.'}
(out/'projection-results.json').write_text(json.dumps(result,indent=2)+'\n')
print('PROJECTION_MANIFEST',json.dumps(result),flush=True)
