"""Scoped exact arithmetic: rational status, two dimension coordinates, canonical difference operands.
SMT Real is used for algebraic counterexample search, not claimed identical to Lean Rat carrier.
"""
import ctypes as C, ctypes.util, json
z=C.CDLL(ctypes.util.find_library('z3'))
def api(n,r,a):
    f=getattr(z,n);f.restype=r;f.argtypes=a;return f
P=C.c_void_p;S=C.c_char_p
cfg=api('Z3_mk_config',P,[])();ctx=api('Z3_mk_context',P,[P])(cfg);api('Z3_del_config',None,[P])(cfg)
run=api('Z3_eval_smtlib2_string',S,[P,S]);version=api('Z3_get_full_version',S,[])().decode()
base='''(set-option :timeout 10000)
(declare-const a Int)(declare-const b Int)
(assert (and (<= 0 a) (<= a 5) (<= 0 b) (<= b 5)))
(declare-const x Real)(declare-const y Real)(declare-const v Real)
(declare-const divide Bool)(declare-const basis Bool)(declare-const diffA Bool)(declare-const diffB Bool)
(declare-const a0 Int)(declare-const a1 Int)(declare-const b0 Int)(declare-const b1 Int)
(declare-const r0 Int)(declare-const r1 Int)
(define-fun status () Int (ite (or (= a 5) (= b 5)) 5 (ite (or (= a 3) (= b 3)) 3 (ite (and (= a 0) (= b 0)) (ite (and divide (= y 0)) 5 0) 2))))
(define-fun rank ((s Int)) Int (ite (= s 5) 3 (ite (= s 3) 2 (ite (= s 0) 0 1))))
(define-fun refStatus () Int (let ((r (ite (> (rank a) (rank b)) (rank a) (rank b)))) (ite (= r 3) 5 (ite (= r 2) 3 (ite (= r 1) 2 (ite (and divide (= y 0)) 5 0))))))
(define-fun dimOK () Bool (and (= r0 (ite divide (- a0 b0) (+ a0 b0))) (= r1 (ite divide (- a1 b1) (+ a1 b1)))))
(define-fun ready () Bool (and basis diffA diffB dimOK))
(define-fun qualified () Bool (and ready (= status 0)))
(define-fun denotation () Bool (and qualified (= v (ite divide (/ x y) (* x y)))))
(define-fun algebraic () Bool (and qualified (ite divide (= (* v y) x) (= v (* x y)))))
'''
queries=[
('status_rank_equivalence','(not (= status refStatus))','unsat'),
('known_iff','(not (= (= status 0) (and (= a 0) (= b 0) (or (not divide) (not (= y 0))))))','unsat'),
('zero_divisor_invalid','(and divide (= a 0) (= b 0) (= y 0) (not (= status 5)))','unsat'),
('invalid_dominates','(and (or (= a 5) (= b 5)) (not (= status 5)))','unsat'),
('withheld_dominates','(and (not (= a 5)) (not (= b 5)) (or (= a 3) (= b 3)) (not (= status 3)))','unsat'),
('absolute_left_rejected','(and qualified (not diffA))','unsat'),
('absolute_right_rejected','(and qualified (not diffB))','unsat'),
('basis_required','(and qualified (not basis))','unsat'),
('dimension_required','(and qualified (not dimOK))','unsat'),
('equal_dimensions_cancel','(and qualified divide (= a0 b0) (= a1 b1) (or (not (= r0 0)) (not (= r1 0))))','unsat'),
('algebraic_equivalence','(not (= denotation algebraic))','unsat'),
('exact_product_witness','(and denotation (not divide) (= x (/ 2 3)) (= y (/ 9 4)) (= v (/ 3 2)))','sat'),
('exact_division_witness','(and denotation divide (= x (/ 2 3)) (= y (/ 9 4)) (= v (/ 8 27)))','sat'),
('mutation_allow_zero','(and divide (= a 0) (= b 0) (= y 0) ready (not qualified))','sat'),
('mutation_ignore_kind','(and (= status 0) basis dimOK (not diffA) diffB (not qualified))','sat'),
('mutation_ignore_dimension','(and (= status 0) basis diffA diffB (not dimOK) (not qualified))','sat'),
]
results=[]
for name,expr,want in queries:
    smt='(reset)\n'+base+'\n(assert '+expr+')\n(check-sat)\n'+('(get-model)\n' if want=='sat' else '')
    out=run(ctx,smt.encode()).decode().strip();actual=out.splitlines()[0];assert actual==want,(name,actual,out)
    results.append(dict(name=name,expected=want,actual=actual,smt=smt,model=out.split('\n',1)[1] if actual=='sat' else None))
print(json.dumps(dict(z3=version,scope='two dimension coordinates; exact rational witnesses within SMT Real algebra; abstract canonical-basis qualification; no rounding or full Lean-SMT correspondence',results=results),indent=2))
