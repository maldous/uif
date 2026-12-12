"""Detached greenfield RC4.2 capacity nonvacuity and bounded SMT checks.

No operational inputs or user data. Whole-theory interpretation and authority
are deliberately outside this typed prospective slice. Expected rows are
separate from symbolic submitted slots, with exact record equality.
"""
import ctypes as C
import ctypes.util
import hashlib
import json
import pathlib

BASE = pathlib.Path(__file__).resolve().parent
PIN = '5536de6da12f7cb0d86d8ce1dbf2e33ea11dd3e0'
CAT = (BASE / 'rc4.2-proposed-catalogue.json').read_bytes()
assert hashlib.sha1(b'blob '+str(len(CAT)).encode()+b'\0'+CAT).hexdigest() == PIN
cat = json.loads(CAT)
trace = {
    'Instance.type': ('TypeDefinition','1'),
    'TypeDefinition.kind': ('TypeKind','1'),
    'TypeDefinition.abstract': ('Boolean','1'),
    'TypeDefinition.identityScheme': ('IdentityScheme','1'),
    'TypeDefinition.parents': ('TypeDefinition','0..*'),
    'BaselineMember.baseline': ('Baseline','1'),
    'BaselineMember.partition': ('Scope','1'),
    'BaselineMember.revision': ('Revision','1'),
    'Revision.namespace': ('Namespace','1'),
    'Revision.kind': ('RecordKind','1'),
    'Revision.subjectId': ('Identifier','1'),
    'Revision.edition': ('Identifier','1'),
    'Resource.instance': ('Instance','1'),
    'Resource.allocationDomain': ('Identifier','1'),
    'Resource.capabilities': ('Capability','1..*'),
    'Resource.exclusive': ('Boolean','1'),
    'Resource.capacity': ('Quantity','0..1'),
    'Lease.resource': ('Resource','1'),
    'Lease.scope': ('Scope','1'),
    'Lease.valid': ('Interval','1'),
    'Lease.fencingToken': ('Integer','1'),
    'Lease.quantity': ('Quantity','0..1'),
    'Lease.issuedAt': ('Instant','1'),
    'Lease.status': ('LeaseStatus','1'),
    'Envelope.journal': ('Identifier','1'),
    'Envelope.recordedSequence': ('Integer','1'),
    'Envelope.recordedAt': ('Instant','1'),
    'Unit.scale': ('Rational','1'),
    'Unit.offset': ('Rational','1'),
    'Unit.basis': ('Identifier','1'),
    'Unit.dimensionVector': ('DimensionVector','1'),
}
fields = {f"{v['record']}.{v['field']}":(v['target'],v['forward']) for v in cat['fields']}
assert all(fields[k]==v for k,v in trace.items())
CIDS = ['C04','C05','C11','C15','C21','C34','C35','C43','C44']
contracts = [r for r in cat['contracts'] if r['id'] in CIDS]
assert len(contracts)==len(CIDS)
assert 'Exclusive allocation domains reject overlapping valid grants' in next(r['contract'] for r in contracts if r['id']=='C11')
refs={r[0]:r for r in cat['referencePolicies']}
assert refs['Resource.instance'][1:7] == ['Instance','1','0..1','none','logical at explicit baseline/time','distinct logical identities']
assert refs['Lease.resource'][5]=='exact revision'
structs={x['name']:{v['field']:v['target'] for v in x['components']} for x in cat['structures']}
assert structs['Interval']=={'start':'Instant','end':'IntervalEnd'}
assert structs['Quantity']=={'amount':'Decimal','unit':'Unit','kind':'QuantityKind'}
assert structs['MetaInterpretation']['timeQuantumSeconds']=='Rational'
assert structs['TemporalView']['recordedSequence']=='Integer'
assert structs['TemporalView']['visibleRevisions']=='Revision'
assert structs['InterpretationProfile']['meta']=='MetaInterpretation'

lib = C.CDLL(ctypes.util.find_library('z3'))
P, S = C.c_void_p, C.c_char_p
def api(name,t,*args):
    f=getattr(lib,name); f.restype=t; f.argtypes=args
    return f
cfg=api('Z3_mk_config',P)()
ctx=api('Z3_mk_context',P,P)(cfg)
api('Z3_del_config',None,P)(cfg)
run=api('Z3_eval_smtlib2_string',S,P,S)
version=api('Z3_get_full_version',S)().decode()

def op(o,*xs):
    return '('+' '.join((o,*(str(x) for x in xs)))+')'
def AND(*xs): return 'true' if not xs else xs[0] if len(xs)==1 else op('and',*xs)
def OR(*xs): return 'false' if not xs else xs[0] if len(xs)==1 else op('or',*xs)
def ADD(*xs): return 0 if not xs else xs[0] if len(xs)==1 else op('+',*xs)
def ITE(c,a,b): return op('ite',c,a,b)
def NOT(x): return op('not',x)
def EQ(a,b): return op('=',a,b)
def LE(a,b): return op('<=',a,b)
def LT(a,b): return op('<',a,b)
def IM(a,b): return op('=>',a,b)
def COUNT(xs): return ADD(*(ITE(x,1,0) for x in xs))
def pairs(xs):
    for i,a in enumerate(xs):
        for b in xs[i+1:]: yield a,b

out=[]
def query(name,base,want,readback=None):
    raw='(reset)\n(set-logic QF_LIRA)\n'+'\n'.join(base)+'\n(check-sat)\n'
    if readback:
        raw+=op('get-value', '('+' '.join(readback)+')')+'\n'
    resp=run(ctx,raw.encode()).decode().strip()
    actual=resp.split('\n',1)[0]
    assert actual==want,(name,resp)
    out.append(dict(case=name, result=actual, stdout=resp, smt=raw))

# Independent prospective source records, not inferred from offered row slots.
# id/resource/scope/journal/seq/recorded/issued/lo/hi/fence/unit/amount.
SOURCE=[
    (401,101,10,45,1,1,0,2,5,1,10,1),
    (402,101,10,45,2,1,1,4,6,2,20,3),
    (403,101,10,45,3,1,1,6,8,3,20,4),
    (404,102,10,45,4,1,0,2,4,1,0,0),
    (405,102,10,45,5,1,1,4,8,2,0,0),
    (406,101,10,45,6,1,1,4,6,4,20,5),
]
KEYS='id res scope jour seq recv issue lo hi fence unit amt'.split()

def setval(source,i,field,value):
    rows=list(source); datum=list(rows[i]); datum[KEYS.index(field)]=value; rows[i]=tuple(datum)
    return rows

def shape(source, water=5, typed_11=302, check='all'):
    b=[]
    def decl(n,t): b.append(f'(declare-const {n} {t})');return n
    def define(n,t,v): b.append(f'(define-fun {n} () {t} {v})');return n
    def ass(v): b.append(op('assert',v))
    frame={'base':8,'partition':10,'knownAt':1,'validAt':2,'journal':45,'watermark':water}
    units={10:(5,19,1),20:(5,19,'(/ 1 2)'),30:(5,79,'(/ 1 2)')}
    unitId=decl('capacityUnit','Int')
    capacitySet=decl('capAmountNumerator','Int')
    ass(AND(EQ(unitId,20),EQ(capacitySet,5)))
    canonical_cap=define('canonicalCapacity','Real',op('*',capacitySet,'(/ 1 2)'))
    tick_num=decl('bootstrapTickNum','Int')
    tick_den=decl('bootstrapTickDen','Int')
    ass(AND(EQ(tick_num,1),EQ(tick_den,1000),LT(0,tick_num),LT(0,tick_den)))
    # Independently selected baseline rows: other partition sA edition 12 is
    # present but cannot satisfy these logical references.
    members=[(8,10,4,1,31,11,typed_11),(8,11,4,1,31,12,302),(8,10,4,1,32,13,302)]
    trank=decl('concreteTypeRank','Int')
    ass(AND(LT(0,trank),LE(trank,4)))
    for resource,logical in ((101,31),(102,32)):
        rev=decl('resolved'+str(resource),'Int')
        tt=decl('instanceType'+str(resource),'Int')
        al=decl('allocationDomain'+str(resource),'Int')
        capability=decl('capability'+str(resource),'Int')
        ass(EQ(al,resource-80))
        ass(EQ(capability,resource+600))
        matches=[AND(EQ(rev,r), EQ(tt,d)) for (base,pt,ns,kind,l,r,d) in members
                 if (base,pt,ns,kind,l)==(frame['base'],frame['partition'],4,1,logical)]
        ass(EQ(COUNT(matches),1))
        ass(EQ(tt,302)) # only concrete entity, child inherited scheme fixed to parent 44
    ass(NOT(EQ('allocationDomain101','allocationDomain102')))

    # Fixed independent journal is globally no-duplicate by exact id and seq.
    assert len({(r[3],r[4]) for r in source})==len({r[0] for r in source})==len(source)
    D=[]
    for i in range(6):
        y={k:decl(f'{k}{i}','Int') for k in KEYS}
        live=decl(f'present{i}','Bool')
        y['on']=live
        D.append(y)
        unit_ok=OR(*(EQ(y['unit'],i) for i,(dim,basis,s) in units.items()
                    if dim==5 and basis==19 and s!=0))
        ass(IM(live,AND(
            EQ(y['scope'],frame['partition']),LT(y['lo'],y['hi']),LE(y['issue'],y['recv']),LE(y['issue'],y['lo']),
            OR(AND(EQ(y['res'],101),unit_ok,LT(0,y['amt'])),
               AND(EQ(y['res'],102),EQ(y['unit'],0),EQ(y['amt'],0))))))
        y['weight']=define(f'w{i}','Real',ITE(EQ(y['res'],102),1,
                            ITE(EQ(y['unit'],10),op('to_real',y['amt']),op('*','(/ 1 2)',y['amt']))))
    assert water>=0
    exp=[r for r in source if r[3]==frame['journal'] and r[4]<=water and r[5]<=frame['knownAt']]
    def match(l,r): return AND(l['on'],*(EQ(l[k],z) for k,z in zip(KEYS,r)))
    for r in exp: ass(EQ(COUNT([match(l,r) for l in D]),1))
    for l in D: ass(IM(l['on'],EQ(COUNT([match(l,r) for r in exp]),1)))

    for a,c in pairs(D):
        ass(IM(AND(a['on'],c['on']),NOT(EQ(a['id'],c['id']))))
        for x,y in ((a,c),(c,a)):
            ass(IM(AND(x['on'],y['on'],EQ(x['res'],y['res']),LT(x['seq'],y['seq'])),LT(x['fence'],y['fence'])))
    def load(d,t,closed=False,raw=False):
        return ADD(*(ITE(AND(x['on'],EQ(x['res'],d),LE(x['lo'],t),
                             (LE if closed else LT)(t,x['hi'])), (x['amt'] if raw else x['weight']), 0)
                     for x in D))
    if check=='all':
        for x in D:
            for e in (x['lo'],x['hi']):
                ass(IM(x['on'],AND(LE(load(101,e),canonical_cap),LE(load(102,e),1))))
    if check=='only2':
        ass(AND(LE(load(101,2),canonical_cap),LE(load(102,2),1)))
    defs={
        'sharedLoad4':define('sharedLoad4','Real',load(101,4)),
        'exclusiveLoad4':define('exclusiveLoad4','Real',load(102,4)),
        'naiveClosedExclusiveLoad4':define('naiveClosedExclusiveLoad4','Real',load(102,4,closed=True)),
        'rawSharedLoad4':define('rawSharedLoad4','Int',load(101,4,raw=True)),
        'selectedCount':define('selectedCount','Int',COUNT([l['on'] for l in D])),
    }
    return b,D,load,defs

ground,d,loads,defs=shape(SOURCE)
def A(prop): return op('assert',prop)
query('one_joint_model_two_domains_saturation_exact_roster',ground+[
    A(AND(EQ(defs['sharedLoad4'],'(/ 5 2)'),EQ(defs['exclusiveLoad4'],1),
          EQ(defs['selectedCount'],5)))],'sat',
    ['canonicalCapacity',*defs,'resolved101','resolved102','bootstrapTickDen'])
q=ground+['(declare-const t Int)',A(OR(LT('canonicalCapacity',loads(101,'t')),LT(1,loads(102,'t'))))]
query('boundary_check_blocks_counterexample_at_any_tick_in_equal_scope',q,'unsat')
query('ordinary_scope_refuses_other_partition_revision',ground+[A(EQ('resolved101',12))],'unsat')
query('non_concrete_instantiation_impossible',shape(SOURCE,typed_11=301)[0],'unsat')
query('cannot_omit_eligible_row',ground+[A(NOT(OR(*(AND(l['on'],EQ(l['id'],402)) for l in d))))],'unsat')
query('cannot_reuse_identity_for_swapped_payload',ground+[A(OR(*(AND(l['on'],EQ(l['id'],402),EQ(l['amt'],2)) for l in d)))],'unsat')
query('equal_recorded_time_new_sequence_does_not_leak',ground+[A(OR(*(AND(l['on'],EQ(l['id'],406)) for l in d)))],'unsat')
query('missing_cross_unit_basis_compatibility',shape(setval(SOURCE,1,'unit',30))[0],'unsat')
query('nonmonotonic_fence_with_increasing_sequence',shape(setval(SOURCE,1,'fence',0))[0],'unsat')
query('exclusive_overlap_at_half_open_segment',shape(setval(SOURCE,4,'lo',3))[0],'unsat')
over=setval(SOURCE,1,'amt',4)
query('shared_overcommit_at_later_segment',shape(over)[0],'unsat')
ib,_,_,_=shape(over,check='only2')
query('single_tick_only_mutant_accepts_later_overcommit',ib+[A(LT('canonicalCapacity','sharedLoad4'))],
      'sat',['canonicalCapacity','sharedLoad4'])
query('inclusive_end_mutant_rejects_legal_adjacency',ground+[
    A(AND(EQ(defs['exclusiveLoad4'],1),EQ(defs['naiveClosedExclusiveLoad4'],2)))],
    'sat',['exclusiveLoad4','naiveClosedExclusiveLoad4'])
query('no_unit_conversion_mutant_rejects_legal_shares',ground+[
    A(AND(LE(defs['sharedLoad4'],'canonicalCapacity'),LT('canonicalCapacity',defs['rawSharedLoad4'])))],
    'sat',['canonicalCapacity','sharedLoad4','rawSharedLoad4'])

# Additional symbolic bounded correspondence: arbitrary starts/ends and real
# quantities on four slots; no numeric witness restrictions at the check.
b=['(declare-const t Int)','(declare-const cap Real)',A(LE(0,'cap'))]
sl=[(f'lo{i}',f'hi{i}',f'amount{i}') for i in range(4)]
for lo,hi,amt in sl:
    b += [f'(declare-const {lo} Int)',f'(declare-const {hi} Int)',f'(declare-const {amt} Real)',
          A(AND(LT(lo,hi),LT(0,amt)))]
def uload(t):
    return ADD(*(ITE(AND(LE(lo,t),LT(t,hi)),amt,0) for lo,hi,amt in sl))
for lo,hi,_ in sl: b.extend([A(LE(uload(lo),'cap')),A(LE(uload(hi),'cap'))])
query('four_arbitrary_intervals_boundary_equivalence', b+[A(LT('cap',uload('t')))],'unsat')

api('Z3_del_context',None,P)(ctx)
print(json.dumps({'pinnedCatalogue':PIN,'z3Version':version,'fieldTrace':trace,'contracts':CIDS,
                  'tests':out,'scope':'Finite prospective two-resource model with exact independently declared roster. Four arbitrary intervals for a separate symbolic boundary test. No proof of full external catalogue translation, authority, lifecycle, actual deployment or admission.'},indent=2,sort_keys=True))
