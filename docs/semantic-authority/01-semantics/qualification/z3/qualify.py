import json, hashlib, platform, pathlib
from z3_native import query, version
root = pathlib.Path(__file__).parent
base = (root/'shared.smt2').read_text()
checks = [
('Q01','(accepted a)','(and (fit a) (= (score a) 1) (= (outcome (ev a)) pass) (= (submitted a) (expected a)))'),
('Q02','(and (is-evidence (ev a)) (not (= (er (ev a)) (selected a))))','(not (accepted a))'),
('Q03','(= (assess a) conflict)','(not (accepted a))'),
('Q04','(not (= (submitted a) (expected a)))','(not (coverage a))'),
('Q05','(> (recorded2 a) (knownAt a))','(not (visible2 a))'),
('Q06','(and (= (watermark a) 1) (= (recorded2 a) 1) (>= (knownAt a) 1))','(not (visible2 a))'),
('Q07','(and (visible2 a) (>= (validAt a) 3) (= (partition a) P))','(= (selected a) none)'),
('Q08','(= (partition a) Q)','(= (selected a) none)'),
('Q09','(and (accepted a) (= (mode a) evolution))','(and (priorTrusted a) (not (seedTrusted a)))'),
('Q10','(and (accepted a) (= (mode a) seed))','(and (seedTrusted a) (not (priorTrusted a)))'),
('Q11','(and (policyComplete a) (= (app1 a) yes) (= (effect1 a) deny))','(not (accepted a))'),
('Q12','(not (policyComplete a))','(not (accepted a))'),
('Q13','(and (accepted a) (not (readGrant a)))','(and (= (exObs a) withheld) (= (valObs a) withheld))'),
('Q14','(not (releaseExist a))','(and (= (exObs a) withheld) (= (valObs a) withheld))'),
('Q15','(lowEq a b)','(and (= (exObs a) (exObs b)) (= (valObs a) (valObs b)))'),
('Q16','(= (project a) (project b))','(and (= (selected a) (selected b)) (= (score a) (score b)) (= (visible1 a) (visible1 b)) (= (visible2 a) (visible2 b)))'),
('Q17','(and (is-evidence (ev a)) (>= (validAt a) (endAt (ev a))))','(not (accepted a))'),
('Q18','(and (= (app1 a) yes) (= (effect1 a) permit) (= (app2 a) unresolved))','(not (accepted a))'),
]
# Deliberately false stronger claims must return SAT countermodels.
challenges = [
('X01','(accepted a)','(= (valObs a) (observed 1))'),
('X02','(and (not (= (selected a) none)) (not (= (selected b) none)) (= (score a) (score b)))','(= (selected a) (selected b))'),
('X03','(visible1 a)','(= (selected a) r1)'),
]

def solve(assertions):
    s = base + '\n' + '\n'.join('(assert '+p+')' for p in assertions) + '\n(check-sat)\n'
    verdict = query(s).strip()
    if verdict not in ('sat','unsat','unknown'): raise RuntimeError(verdict)
    return {'status':verdict,'model':query(s+'(get-model)\n') if verdict=='sat' else None}

def obligation(row):
    name,p,c=row
    witness=solve([p]); counter=solve([p,'(not '+c+')'])
    return {'id':name,'premise':p,'conclusion':c,'premiseResult':witness,'counterexampleResult':counter,'entailed':witness['status']=='sat' and counter['status']=='unsat'}
result={'candidateBlob':'5536de6da12f7cb0d86d8ce1dbf2e33ea11dd3e0','engine':'Z3 native C API','version':version,'python':platform.python_version(),'theorySHA256':hashlib.sha256(base.encode()).hexdigest(),'scope':'Restricted shared profile, unbounded integer times, finite two revisions/two policies/one evidence and claim key/two facets. Exact evidence authority and replacement are modeled assumptions. Not full C01–C51 translation or independently checked proof certificate.','base':solve([]),'obligations':[obligation(r) for r in checks],'challenges':[obligation(r) for r in challenges]}
result['stats']={'entailed':sum(r['entailed'] for r in result['obligations']),'obligations':len(checks),'refutedChallenges':sum(r['counterexampleResult']['status']=='sat' for r in result['challenges']),'challenges':len(challenges)}
(root/'results.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(result['stats'])); print('engine',version)
for r in result['obligations']+result['challenges']: print(r['id'],r['premiseResult']['status'],r['counterexampleResult']['status'])
assert result['stats']['entailed']==len(checks) and result['stats']['refutedChallenges']==len(challenges)
