"""Scoped C35/C43 affine quantity relation checks; SMT Real is not a proved Rat translation."""
import ctypes as C, ctypes.util, json
z=C.CDLL(ctypes.util.find_library('z3'))
def api(n,r,a):
    f=getattr(z,n);f.restype=r;f.argtypes=a;return f
P=C.c_void_p;S=C.c_char_p
cfg=api('Z3_mk_config',P,[])();ctx=api('Z3_mk_context',P,[P])(cfg);api('Z3_del_config',None,[P])(cfg)
run=api('Z3_eval_smtlib2_string',S,[P,S]);version=api('Z3_get_full_version',S,[])().decode()
base='''(set-option :timeout 10000)
(declare-const a Real)(declare-const b Real)(declare-const r Real)
(declare-const sa Real)(declare-const sb Real)(declare-const sr Real)
(declare-const oa Real)(declare-const ob Real)(declare-const orr Real)
(declare-const aa Bool)(declare-const ab Bool)(declare-const ar Bool)
(declare-const ba Int)(declare-const bb Int)(declare-const br Int)
(declare-const da Int)(declare-const db Int)(declare-const dr Int)
(declare-const subtract Bool)
(define-fun ma () Real (+ (* sa a) (ite aa oa 0)))
(define-fun mb () Real (+ (* sb b) (ite ab ob 0)))
(define-fun mr () Real (+ (* sr r) (ite ar orr 0)))
(define-fun compatAB () Bool (and (= ba bb) (= da db) (> sa 0) (> sb 0)))
(define-fun compatAR () Bool (and (= ba br) (= da dr) (> sa 0) (> sr 0)))
(define-fun convert () Bool (and compatAB (= aa ab) (= ma mb)))
(define-fun inverseConvert () Bool (and compatAB (= aa ab) (= b (/ (- ma (ite ab ob 0)) sb))))
(define-fun kindOK () Bool (ite subtract (and (or aa (not ab)) (= ar (and aa (not ab)))) (and (not (and aa ab)) (= ar (or aa ab)))))
(define-fun result () Bool (and compatAB compatAR kindOK (= mr (ite subtract (- ma mb) (+ ma mb)))))
'''
queries=[
('conversion_inverse_equivalence','(not (= convert inverseConvert))','unsat'),
('difference_offset_invariance','(and (not aa) (not (= ma (* sa a))))','unsat'),
('basis_mismatch','(and convert (not (= ba bb)))','unsat'),
('dimension_mismatch','(and convert (not (= da db)))','unsat'),
('nonpositive_scale','(and convert (<= sb 0))','unsat'),
('kind_mismatch','(and convert (not (= aa ab)))','unsat'),
('absolute_sum_invalid','(and result (not subtract) aa ab)','unsat'),
('absolute_subtraction_difference','(and result subtract aa ab ar)','unsat'),
('difference_minus_absolute_invalid','(and result subtract (not aa) ab)','unsat'),
('absolute_plus_difference_absolute','(and result (not subtract) aa (not ab) (not ar))','unsat'),
('difference_plus_difference_difference','(and result (not subtract) (not aa) (not ab) ar)','unsat'),
('absolute_conversion_witness','(and convert aa (= a 4) (= sa 2) (= oa 3) (= sb 1) (= ob 0) (= b 11))','sat'),
('difference_conversion_witness','(and convert (not aa) (= a 4) (= sa 2) (= oa 3) (= sb 1) (= ob 0) (= b 8))','sat'),
('affine_subtraction_witness','(and result subtract aa ab (not ar) (= a 4) (= b 3) (= sa 2) (= sb 2) (= oa 3) (= ob 3) (= sr 1) (= r 2))','sat'),
('mutation_apply_offset_to_difference','(and convert (not aa) (= a 4) (= sa 2) (= oa 3) (= sb 1) (= ob 0) (not (= (+ (* sa a) oa) (+ (* sb b) ob))))','sat'),
('mutation_permit_absolute_sum','(and compatAB compatAR (not subtract) aa ab ar (= mr (+ ma mb)) (not result))','sat'),
]
results=[]
for name,expr,want in queries:
    smt='(reset)\n'+base+'\n(assert '+expr+')\n(check-sat)\n'+('(get-model)\n' if want=='sat' else '')
    out=run(ctx,smt.encode()).decode().strip();actual=out.splitlines()[0];assert actual==want,(name,actual,out)
    results.append(dict(name=name,expected=want,actual=actual,smt=smt,model=out.split('\n',1)[1] if actual=='sat' else None))
print(json.dumps(dict(z3=version,scope='Affine quantities on exact real arithmetic, abstract dimension/basis tokens and positive scales; rational witnesses; no catalogue or Rat translation proof',results=results),indent=2))
