import json
import platform
import sympy
from sympy import symbols, And, Or, Not, Equivalent, Implies, Xor
from sympy.logic.inference import satisfiable


def obligation(name, premises, conclusion):
    p = And(*premises)
    witness = satisfiable(p, algorithm='dpll2')
    countermodel = satisfiable(And(p, Not(conclusion)), algorithm='dpll2')
    def encode(model):
        return False if model is False else {str(k): bool(v) for k, v in sorted(model.items(), key=lambda item: str(item[0]))}
    return {'name': name, 'premises': str(p), 'conclusion': str(conclusion), 'premise_witness': encode(witness), 'countermodel': encode(countermodel), 'entailed': witness is not False and countermodel is False}

# Proposed finite Boolean observer projection: public request slot fixed; existence/value release explicit.
e1,e2,s1,s2,re,rv,oe1,oe2,ov1,ov2 = symbols('e1 e2 s1 s2 re rv oe1 oe2 ov1 ov2')
well_formed = Implies(rv, re)
projection = [well_formed, Equivalent(oe1, And(re,e1)), Equivalent(oe2, And(re,e2)), Equivalent(ov1, And(rv,e1,s1)), Equivalent(ov2, And(rv,e2,s2))]
low_equal = And(Implies(re, Equivalent(e1,e2)), Implies(And(rv,e1,e2), Equivalent(s1,s2)))
obs_equal = And(Equivalent(oe1,oe2),Equivalent(ov1,ov2))
p, n, evaluated, result_known, result_qualifies = symbols('p n evaluated result_known result_qualifies')
support = [Equivalent(result_known,evaluated), Equivalent(result_qualifies,And(evaluated,p,Not(n)))]
grant, complete, permit, deny, indeterminate, authorised = symbols('grant complete permit deny indeterminate authorised')
authority = [Equivalent(authorised,And(grant,complete,permit,Not(deny),Not(indeterminate)))]
checks = [
    obligation('observer equivalence implies identical finite public observations', projection+[low_equal], obs_equal),
    obligation('existence not released implies no existence observation', projection+[Not(re)], And(Not(oe1),Not(oe2))),
    obligation('value not released implies no value observation', projection+[Not(rv)], And(Not(ov1),Not(ov2))),
    obligation('complete evaluation with neither support is known and not qualified', support+[evaluated,Not(p),Not(n)], And(result_known,Not(result_qualifies))),
    obligation('incomplete evaluation never qualifies', support+[Not(evaluated)], And(Not(result_known),Not(result_qualifies))),
    obligation('conflicting support never qualifies', support+[evaluated,p,n], Not(result_qualifies)),
    obligation('admission requires complete selection and competent grant', authority+[authorised], And(complete,grant)),
    obligation('indeterminate policy cannot authorise', authority+[indeterminate], Not(authorised)),
    obligation('denial cannot authorise', authority+[deny], Not(authorised)),
]
print(json.dumps({'engine': 'SymPy dpll2', 'version': sympy.__version__, 'python': platform.python_version(), 'scope': 'Finite propositional encoding of selected proposed semantic properties, not full RC4.1 or RC4.2 theory. Boolean observations omit richer statuses, metadata, and operational channels. No independent translation proof.', 'checks': checks}, indent=2))
