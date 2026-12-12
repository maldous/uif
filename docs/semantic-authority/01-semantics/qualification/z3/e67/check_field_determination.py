"""Final determination outcome correspondence over the pinned three-slot E67 model.
The original model's per-edge qualification oracle is retained. This is not
catalogue-wide satisfiability, nor verified serialization or proof certificates.
"""
import contextlib, io, runpy, pathlib, json, hashlib
path=pathlib.Path(__file__).with_name('check_integrated_correspondence.py')
with contextlib.redirect_stdout(io.StringIO()):
    base=runpy.run_path(str(path))
A,O,Not,Eq,Le,Lt,Imp,decl,define,ass=[base[x] for x in ('A','O','Not','Eq','Le','Lt','Imp','decl','define','ass')]
b=base['b']; raw=base['raw']; sub=base['sub']; N=base['N']; run=base['run'];ctx=base['ctx']
for j in range(N):
    decl(f'verdict{j}','Int');ass(A(Le(0,f'verdict{j}'),Le(f'verdict{j}',2)))
# 0 pass, 1 fail, 2 unknown verdict; 0 incomplete, 1 conflict, 2 passed, 3 failed outcome.
for prefix,complete in [('i','indexedComplete'),('e','extensionalComplete')]:
    for v in range(3):define(f'{prefix}present{v}',O(*(A(f'{prefix}eff{j}',Eq(f'verdict{j}',v)) for j in range(N))))
    p,f,u=[f'{prefix}present{v}' for v in range(3)]
    b.append(f'(define-fun {prefix}result () Int (ite (not {complete}) 0 (ite (and {p} {f}) 1 (ite {u} 0 (ite {p} 2 (ite {f} 3 0))))))')
q=[('result_equivalence',Not(Eq('iresult','eresult')),'unsat'),('passed_iff',Not(Eq(Eq('iresult',2),A('indexedComplete','ipresent0',Not('ipresent1'),Not('ipresent2')))),'unsat'),('failed_iff',Not(Eq(Eq('iresult',3),A('indexedComplete','ipresent1',Not('ipresent0'),Not('ipresent2')))),'unsat'),('conflict_iff',Not(Eq(Eq('iresult',1),A('indexedComplete','ipresent0','ipresent1'))),'unsat'),('incomplete_blocks',A(Not('indexedComplete'),Not(Eq('iresult',0))),'unsat'),('no_effective_never_passes',A(*(Not(f'ieff{j}') for j in range(N)),Eq('iresult',2)),'unsat'),('conflicting_outcome_witness',Eq('iresult',1),'sat'),('failed_outcome_witness',Eq('iresult',3),'sat'),('unknown_outcome_witness',A('indexedComplete','ipresent2',Not('ipresent1'),Eq('iresult',0)),'sat')]
# Match the Lean two-record witness exactly up to its compressed key ID.
fixed=[Eq('journal',1),Eq('key',1),Eq('watermark',2),Eq('knownAt',2),Eq('validAt',2),'p0','p1',Not('p2'),Eq('id0',1),Eq('id1',2),Eq('verdict0',1),Eq('verdict1',0)]
for i in range(2):fixed += [Eq(f'j{i}',1),Eq(f'k{i}',1),Eq(f'seq{i}',i+1),Eq(f'recorded{i}',i+1),Eq(f'assessed{i}',i+1),Eq(f'start{i}',0),Eq(f'finish{i}',5)]
fixed += ['row0','row1',Not('row2'),Eq('src0',0),Eq('src1',1),Not('has00'),Not('has01'),'has10',Not('has11'),'bp1',Eq('bound1',2),Eq('tgt10',1),'q10','sub0',Not('sub1'),Not('sub2'),Eq('ssrc0',1),Eq('stgt0',1),'sbp0',Eq('sbound0',2)]
q += [('lean_shared_witness',A(*fixed,'indexedComplete','isup0','ieff1',Eq('iresult',2),Eq('eresult',2)),'sat'),('lean_shared_witness_counterexample',A(*fixed,Not(Eq('iresult',2))),'unsat')]
# Replace the submitted edge presence only, retaining the declaration.
omit=[Not('sub0') if x=='sub0' else x for x in fixed]
q += [('omitted_edge_incomplete',A(*omit,Not(Eq('iresult',0))),'unsat'),('omission_countermodel_to_ignore_closure',A(*omit,'ipresent0',Not('indexedComplete'),Eq('iresult',0)),'sat')]
results=[]
for name,expr,expected in q:
    smt='(reset)\n'+'\n'.join(b)+'\n(assert '+expr+')\n(check-sat)\n'+('(get-model)\n' if expected=='sat' else '')
    out=run(ctx,smt.encode()).decode().strip();actual=out.splitlines()[0];assert actual==expected,(name,actual,out[:2000])
    results.append(dict(name=name,expected=expected,actual=actual,smt=smt,model=out.split('\n',1)[1] if actual=='sat' else None))
print(json.dumps(dict(z3=base['version'],source_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),scope='Three record slots; shared two-record example; authority qualification remains an external predicate and key compressed; no full E67 theorem or serializer correctness',results=results),indent=2))
