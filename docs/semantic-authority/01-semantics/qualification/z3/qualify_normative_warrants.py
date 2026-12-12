import concurrent.futures
import hashlib
import json
import os
import pathlib
import re
import z3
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
# Retain all top-level assertions and datatype declarations. Prune only unused
# declaration/definition commands, including entire mutually recursive groups.
# This is a query optimization, not a proof of whole-theory SAT.
def parse_commands(source):
    tokens=re.findall(r'"(?:[^"]|"")*"|\|[^|]*\||[()]|[^\s()]+',
                      '\n'.join(line.split(';',1)[0] for line in source.splitlines()))
    def parse(i):
        if tokens[i]!='(': return tokens[i],i+1
        xs=[]; i+=1
        while tokens[i]!=')':
            x,i=parse(i); xs.append(x)
        return xs,i+1
    rows=[]; i=0
    while i<len(tokens):
        x,i=parse(i); rows.append(x)
    return rows
def render(x):
    return '('+' '.join(render(y) for y in x)+')' if isinstance(x,list) else x
def atoms(x):
    if isinstance(x,list):
        for y in x: yield from atoms(y)
    else: yield x
commands=parse_commands(base)
definitions={}
mandatory=[]
for i,c in enumerate(commands):
    head=c[0]
    if head in ('declare-const','declare-fun','define-fun','define-fun-rec'):
        definitions[c[1]]=i
    elif head=='define-funs-rec':
        for f in c[1]: definitions[f[0]]=i
    elif head in ('declare-datatypes','declare-sort','declare-datatype','assert','set-option','set-logic'):
        mandatory.append(i)
    else: raise RuntimeError('Unclassified SMT command: '+head)
def slice_base(conditions):
    included=set(mandatory)
    todo=list({x for i in mandatory for x in atoms(commands[i])}|
              {x for c in conditions for x in atoms(parse_commands(c))})
    done=set()
    while todo:
        name=todo.pop()
        if name in done: continue
        done.add(name)
        i=definitions.get(name)
        if i is not None and i not in included:
            included.add(i);todo.extend(atoms(commands[i]))
    assert set(mandatory)<=included
    return '\n'.join(render(c) for i,c in enumerate(commands) if i in included)+'\n'
# Parse the entire original theory independently, even if a query is sliced.
z3.parse_smt2_string(base)
print('FULL_THEORY_PARSE PASS',len(commands),flush=True)
def solve(conditions, model=False, sliced=True):
    selected_base = slice_base(conditions) if sliced else base
    script = selected_base + '\n' + '\n'.join('(assert '+p+')' for p in conditions) + '\n(check-sat)\n'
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
    return {'status':status,'sliced':sliced,'queryBaseSHA256':hashlib.sha256(selected_base.encode()).hexdigest(),'model':'\n'.join(lines[1:]) if model and status=='sat' else None,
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
full_base_result=solve([],sliced=False)
base_result=solve([])
print('NORMATIVE_BASE', json.dumps({'version':version,'status':base_result['status'],'error':base_result.get('stdout'),'fullBase':full_base_result['status']}),flush=True)
if base_result['status'] != 'sat':
    (out/'results.json').write_text(json.dumps({'base':base_result,'version':version},indent=2)+'\n')
    raise SystemExit('Shared theory baseline unresolved')
with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
    results=list(pool.map(check,plan['rows']))
joint=solve([plan['jointWitness']['premise'],*plan['jointWitness']['witnessExtra']],model=True)
summary={'candidateBlob':plan['candidateBlob'],'version':version,
         'sourceSHA256':{p:sha(p) for p in [*files,'normative-warrants-queries.json','qualify_normative_warrants.py']},
         'requirements':len(results),'entailed':sum(r['entailed'] for r in results),
         'joint':joint['status'],'base':base_result['status'],'fullBase':full_base_result['status'],'fullTheoryParse':'pass',
         'unresolved':[{'id':r['id'],'premise':r['premiseWitness']['status'],
                        'counterexample':r['counterexample']['status']} for r in results if not r['entailed']],
         'scope':plan['scope']}
data={'summary':summary,'base':base_result,'fullBase':full_base_result,'jointWitness':joint,'results':results,'queryPlan':plan}
(out/'results.json').write_text(json.dumps(data,indent=2)+'\n')
(out/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
print('NORMATIVE_SUMMARY',json.dumps(summary),flush=True)
print('NORMATIVE_RAW_SHA256',hashlib.sha256((out/'results.json').read_bytes()).hexdigest(),flush=True)
# These are scoped clause warrants only; even all passing is not full parent acceptance.
sys.exit(0 if summary['entailed']==52 and joint['status']=='sat' and joint.get('model') else 1)
