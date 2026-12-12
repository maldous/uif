"""Scoped C31 scalar status and conditional denotation checks, not full AST correspondence."""
import ctypes as C, ctypes.util, json
z=C.CDLL(ctypes.util.find_library('z3'))
def api(n,r,a):
 f=getattr(z,n);f.restype=r;f.argtypes=a;return f
P=C.c_void_p;S=C.c_char_p
cfg=api('Z3_mk_config',P,[])();ctx=api('Z3_mk_context',P,[P])(cfg);api('Z3_del_config',None,[P])(cfg)
run=api('Z3_eval_smtlib2_string',S,[P,S]);version=api('Z3_get_full_version',S,[])().decode()
base='''(set-logic QF_LIA)
; status: known=0 absent=1 unknown=2 withheld=3 notApplicable=4 invalid=5
(declare-const a Int)(declare-const b Int)(declare-const c Int)
(declare-const x Bool)(declare-const y Bool)(declare-const cond Bool)
(assert (and (<= 0 a) (<= a 5) (<= 0 b) (<= b 5) (<= 0 c) (<= c 5)))
(define-fun rank ((s Int)) Int (ite (= s 5) 3 (ite (= s 3) 2 (ite (= s 0) 0 1))))
(define-fun unrank ((r Int)) Int (ite (= r 3) 5 (ite (= r 2) 3 (ite (= r 1) 2 0))))
(define-fun strict () Int (ite (or (= a 5) (= b 5)) 5 (ite (or (= a 3) (= b 3)) 3 (ite (and (= a 0) (= b 0)) 0 2))))
(define-fun reference () Int (unrank (ite (> (rank a) (rank b)) (rank a) (rank b))))
(define-fun sel () Int (ite (= c 0) (ite cond a b) (unrank (rank c))))
(define-fun selectRef () Int (ite (= c 5) 5 (ite (= c 3) 3 (ite (= c 0) (ite cond a b) 2))))
(define-fun knownAnd () Bool (and (= strict 0) x y))
(define-fun knownOr () Bool (and (= strict 0) (or x y)))
'''
queries=[('strict_rank_equivalence','(not (= strict reference))','unsat'),('conditional_equivalence','(not (= sel selectRef))','unsat'),('invalid_dominates','(and (or (= a 5) (= b 5)) (not (= strict 5)))','unsat'),('withheld_dominates','(and (not (= a 5)) (not (= b 5)) (or (= a 3) (= b 3)) (not (= strict 3)))','unsat'),('known_exactly_both','(not (= (= strict 0) (and (= a 0) (= b 0))))','unsat'),('unknown_not_false_and','(and (= a 0) (not x) (= b 2) (= strict 0))','unsat'),('unknown_not_true_or','(and (= a 0) x (= b 2) knownOr)','unsat'),('unknown_equal_branches','(and (= c 2) (= a b) (not (= sel 2)))','unsat'),('selected_branch_ignores_other','(and (= c 0) cond (= a 0) (= b 5) (not (= sel 0)))','unsat'),('unselected_invalid_witness','(and (= c 0) cond (= a 0) (= b 5) (= sel 0))','sat'),('known_positive_witness','(and (= a 0) (= b 0) knownAnd)','sat'),('nonknown_witness','(and (= a 1) (= b 4) (= strict 2))','sat'),('mutation_short_circuit','(and (= a 0) (not x) (= b 2) (not (= strict (ite (and (= a 0) (not x)) 0 strict))))','sat'),('mutation_equal_branch_shortcut','(and (= c 2) (= a b) (= a 0) (not (= sel (ite (= a b) a sel))))','sat')]
results=[]
for name,formula,expected in queries:
 smt='(reset)\n'+base+'\n(assert '+formula+')\n(check-sat)\n'+('(get-model)\n' if expected=='sat' else '')
 out=run(ctx,smt.encode()).decode().strip();actual=out.splitlines()[0]
 assert actual==expected,(name,actual,out)
 results.append(dict(name=name,expected=expected,actual=actual,smt=smt,model=out.split('\n',1)[1] if actual=='sat' else None))
print(json.dumps(dict(z3=version,scope='six statuses, Boolean payloads, strict binary and conditional fragment; no catalogue decoder or full typed atomic correspondence',results=results),indent=2))
