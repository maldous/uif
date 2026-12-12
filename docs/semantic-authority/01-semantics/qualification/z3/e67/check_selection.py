"""Scoped E67 finite qualification, not full RC4.2 authority semantics.
Uses native Z3 API via ctypes; 3 symbolic journal slots, no operational actions.
"""
import ctypes as C, ctypes.util, json
z=C.CDLL(ctypes.util.find_library('z3'))
def api(n, result, args):
    f=getattr(z,n); f.restype=result; f.argtypes=args; return f
P=C.c_void_p; S=C.c_char_p
cfg=api('Z3_mk_config',P,[])(); ctx=api('Z3_mk_context',P,[P])(cfg); api('Z3_del_config',None,[P])(cfg)
run=api('Z3_eval_smtlib2_string',S,[P,S]); version=api('Z3_get_full_version',S,[])().decode()
N=3
base=['(set-logic QF_LIA)']
def decl(n,t): base.append(f'(declare-const {n} {t})')
def define(n,t,e): base.append(f'(define-fun {n} () {t} {e})')
for x in ['watermark','knownAt','validAt']: decl(x,'Int')
for i in range(N):
    for x in ['present','sameJournal','sameKey','boundaryPresent','qualifiedReplacement']:
        decl(f'{x}{i}','Bool')
    for x in ['seq','recorded','assessed','start','finish','boundary']: decl(f'{x}{i}','Int')
    define(f'visible{i}','Bool',f'(and present{i} sameJournal{i} (<= seq{i} watermark) (<= recorded{i} knownAt))')
    define(f'relevant{i}','Bool',f'(and visible{i} sameKey{i})')
    define(f'current{i}','Bool',f'(and relevant{i} (<= assessed{i} validAt) (<= start{i} validAt) (< validAt finish{i}))')
    for j in range(N):
        decl(f'raw{i}{j}','Bool'); decl(f'submitted{i}{j}','Bool')
        define(f'derived{i}{j}','Bool',f'(and relevant{i} raw{i}{j})')
for i in range(N):
    for j in range(N):
        define(f'valid{i}{j}','Bool',f'(and derived{i}{j} relevant{j} {str(i!=j).lower()} (< assessed{j} assessed{i}) boundaryPresent{i} (<= assessed{i} boundary{i}) qualifiedReplacement{i})')
        define(f'suppress{i}{j}','Bool',f'(and valid{i}{j} (<= boundary{i} validAt))')
for j in range(N):
    define(f'effective{j}','Bool',f'(and current{j} (not (or '+ ' '.join(f'suppress{i}{j}' for i in range(N))+')))')
exact='(and '+' '.join(f'(= derived{i}{j} submitted{i}{j})' for i in range(N) for j in range(N))+')'
valid='(and '+' '.join(f'(=> derived{i}{j} valid{i}{j})' for i in range(N) for j in range(N))+')'
define('complete','Bool',f'(and {exact} {valid})')
# A positive witness includes a live replacement, an expired predecessor, and a visible unrelated key.
witness='(and complete effective1 suppress10 (not effective0) relevant0 relevant1 visible2 (not sameKey2) (not current0))'
queries=[('joint_scoped_witness',witness,'sat'),('omitted_link','(and complete derived10 (not submitted10))','unsat'),('extra_link','(and complete submitted10 (not derived10))','unsat'),('missing_boundary','(and complete derived10 (not boundaryPresent1))','unsat'),('unqualified_replacement','(and complete derived10 (not qualifiedReplacement1))','unsat'),('cross_key','(and complete derived10 (not sameKey0))','unsat'),('invisible_target','(and complete derived10 (not visible0))','unsat'),('self_link','(and complete derived11)','unsat'),('equal_assessment_time','(and complete derived10 (= assessed0 assessed1))','unsat'),('early_suppression','(and suppress10 (< validAt boundary1))','unsat'),('expired_replacement_no_resurrection','(and complete suppress10 (<= finish1 validAt) effective0)','unsat'),('future_record_exclusion','(and derived10 (> recorded1 knownAt))','unsat'),('watermark_exclusion','(and derived10 (> seq1 watermark))','unsat'),('two_cycle','(and complete derived10 derived01)','unsat'),('three_cycle','(and complete derived10 derived21 derived02)','unsat')]
# Mutation checks: each weakened interpretation admits an excluded state.
queries += [('mutant_omission',f'(and {valid} derived10 (not submitted10))','sat'),('mutant_ignore_boundary','(and derived10 relevant0 (< assessed0 assessed1) qualifiedReplacement1 (not boundaryPresent1))','sat'),('mutant_expiry_restores','(and complete suppress10 current0 (<= finish1 validAt))','sat')]
results=[]
for name,expr,expected in queries:
    script='(reset)\n'+'\n'.join(base)+f'\n(assert {expr})\n(check-sat)\n'+('(get-model)\n' if expected=='sat' else '')
    out=run(ctx,script.encode()).decode().strip(); status=out.splitlines()[0]
    results.append(dict(name=name,expected=expected,actual=status,passed=status==expected,model=out.split('\n',1)[1] if status=='sat' and '\n' in out else None))
print(json.dumps({'z3':version,'scope':'3 symbolic slots; supplied qualifiedReplacement and independent journal facts; not whole E67','catalogue':'5536de6da12f7cb0d86d8ce1dbf2e33ea11dd3e0','results':results},indent=2))
assert all(x['passed'] for x in results)
