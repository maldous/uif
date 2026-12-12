import concurrent.futures
import hashlib
import json
import os
import pathlib
import subprocess
import sys

root = pathlib.Path(__file__).resolve().parent
out = pathlib.Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
files = ['shared.smt2','extension.smt2','nested-equality.smt2','authority-history.smt2',
         'assurance-review.smt2','closure-review.smt2','normative-warrants-core.smt2']
plan = json.loads((root/'normative-warrants-queries.json').read_text())
assert len(plan['rows']) == 52 and len({r['id'] for r in plan['rows']}) == 52
base = '\n'.join((root/p).read_text() for p in files)
def sha(p): return hashlib.sha256((root/p).read_bytes()).hexdigest()
def solve(conditions, model=False):
    script = base + '\n' + '\n'.join('(assert '+p+')' for p in conditions) + '\n(check-sat)\n'
    if model: script += '(get-model)\n'
    try:
        p = subprocess.run(['z3','-in','-smt2','-T:18'], input=script, text=True,
                           capture_output=True, timeout=22)
    except subprocess.TimeoutExpired:
        return {'status':'timeout','model':None}
    lines = p.stdout.splitlines()
    # Parse errors invalidate the result; never interpret later SAT as successful parsing.
    errors = [s for s in lines if s.startswith('(error')]
    status = lines[0].strip() if lines else 'no-output'
    if status not in ('sat','unsat','unknown','timeout'):
        status = 'error'
    if errors or p.stderr.strip() or p.returncode != 0:
        # A non-SAT query deliberately asking for a model may report model unavailable.
        # Preserve this output; it cannot become a passing witness.
        if status == 'sat' or not model or any('model is not available' not in e for e in errors):
            status = 'error'
    return {'status':status,'model':'\n'.join(lines[1:]) if model and status=='sat' else None,
            'stdout':p.stdout if status=='error' else None,'stderr':p.stderr or None,
            'returncode':p.returncode,'errors':errors}
def check(row):
    p = row['premise']
    witness = solve([p,*row['witnessExtra']],model=True)
    # Counterexample query never inherits the witness fixture.
    counter = solve([p,'(not '+row['conclusion']+')'])
    if counter['status']=='sat':
        counter['countermodel'] = solve([p,'(not '+row['conclusion']+')'], model=True)
    ok = witness['status']=='sat' and bool(witness['model']) and counter['status']=='unsat'
    result={'id':row['id'],'premiseWitness':witness,'counterexample':counter,'entailed':ok}
    print('WARRANT_RESULT', json.dumps({'id':row['id'],'premise':witness['status'],
          'counterexample':counter['status'],'entailed':ok}),flush=True)
    return result
version=subprocess.check_output(['z3','--version'],text=True).strip()
base_result=solve([])
print('NORMATIVE_BASE', json.dumps({'version':version,'status':base_result['status'],'error':base_result.get('stdout')}),flush=True)
if base_result['status'] != 'sat':
    (out/'results.json').write_text(json.dumps({'base':base_result,'version':version},indent=2)+'\n')
    raise SystemExit('Shared theory baseline unresolved')
with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
    results=list(pool.map(check,plan['rows']))
joint=solve([plan['jointWitness']['premise'],*plan['jointWitness']['witnessExtra']],model=True)
summary={'candidateBlob':plan['candidateBlob'],'version':version,
         'sourceSHA256':{p:sha(p) for p in [*files,'normative-warrants-queries.json','qualify_normative_warrants.py']},
         'requirements':len(results),'entailed':sum(r['entailed'] for r in results),
         'joint':joint['status'],'base':base_result['status'],
         'unresolved':[{'id':r['id'],'premise':r['premiseWitness']['status'],
                        'counterexample':r['counterexample']['status']} for r in results if not r['entailed']],
         'scope':plan['scope']}
data={'summary':summary,'base':base_result,'jointWitness':joint,'results':results,'queryPlan':plan}
(out/'results.json').write_text(json.dumps(data,indent=2)+'\n')
(out/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
print('NORMATIVE_SUMMARY',json.dumps(summary),flush=True)
print('NORMATIVE_RAW_SHA256',hashlib.sha256((out/'results.json').read_bytes()).hexdigest(),flush=True)
# These are scoped clause warrants only; even all passing is not full parent acceptance.
sys.exit(0 if summary['entailed']==52 and joint['status']=='sat' and joint.get('model') else 1)
