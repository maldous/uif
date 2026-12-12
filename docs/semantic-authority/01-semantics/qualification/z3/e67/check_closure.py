"""Additional bounded structural closure checks for revised E67 candidate.
Independent record slots and field-row slots; no claim of field authenticity.
"""
import ctypes as C, ctypes.util, json
z=C.CDLL(ctypes.util.find_library('z3'))
def api(n, rest, args):
    f=getattr(z,n); f.restype=rest; f.argtypes=args; return f
P=C.c_void_p; S=C.c_char_p
cfg=api('Z3_mk_config',P,[])(); ctx=api('Z3_mk_context',P,[P])(cfg); api('Z3_del_config',None,[P])(cfg)
run=api('Z3_eval_smtlib2_string',S,[P,S]); version=api('Z3_get_full_version',S,[])().decode()
N=3
b=['(set-logic QF_LIA)']
for i in range(N):
    b.extend([f'(declare-const record{i} Bool)',f'(declare-const row{i} Bool)',f'(declare-const source{i} Int)'])
    for j in range(N): b.append(f'(declare-const multiplicity{i}{j} Int)')
def conj(xs): return '(and '+' '.join(xs)+')'
def disj(xs): return '(or '+' '.join(xs)+')'
source_ok=conj(f'(=> row{i} {disj(f"(and record{j} (= source{i} {j}))" for j in range(N))})' for i in range(N))
exact=conj(f'(= (+ '+ ' '.join(f'(ite (and row{i} (= source{i} {j})) 1 0)' for i in range(N))+f') (ite record{j} 1 0))' for j in range(N))
sets=conj(f'(=> row{i} (and (<= 0 multiplicity{i}{j}) (<= multiplicity{i}{j} 1)))' for i in range(N) for j in range(N))
closed=conj([source_ok,exact,sets]); b.append(f'(define-fun closed () Bool {closed})')
q=[('permuted_nonempty_journal','(and closed record0 record1 record2 row0 row1 row2 (= source0 2) (= source1 0) (= source2 1) (= multiplicity10 1))','sat'),('phantom_source','(and closed row0 (= source0 0) (not record0))','unsat'),('source_outside_domain','(and closed row0 (= source0 3))','unsat'),('missing_field_row','(and closed record0 '+conj(f'(not (and row{i} (= source{i} 0)))' for i in range(N))+')','unsat'),('duplicate_source_rows','(and closed row0 row1 (= source0 source1))','unsat'),('duplicate_supersedes_member','(and closed row0 (= multiplicity01 2))','unsat'),('mutant_missing_row',f'(and {source_ok} {sets} record0 (not row0) (not row1) (not row2))','sat'),('mutant_duplicate_member',f'(and {source_ok} {exact} row0 (= multiplicity01 2))','sat')]
results=[]
for name,formula,expected in q:
    out=run(ctx,('(reset)\n'+'\n'.join(b)+f'\n(assert {formula})\n(check-sat)\n'+('(get-model)\n' if expected=='sat' else '')).encode()).decode().strip()
    actual=out.splitlines()[0]; results.append(dict(name=name,expected=expected,actual=actual,passed=expected==actual,model=out.split('\n',1)[1] if actual=='sat' and '\n' in out else None))
print(json.dumps({'z3':version,'scope':'3 independently represented record and field-row slots; exact source slot and set multiplicity; no authenticity proof','catalogue':'5536de6da12f7cb0d86d8ce1dbf2e33ea11dd3e0','results':results},indent=2))
assert all(x['passed'] for x in results)
