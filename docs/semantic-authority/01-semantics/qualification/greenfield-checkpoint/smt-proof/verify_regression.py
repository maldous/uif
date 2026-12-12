"""Read actual generated files, run Lean validator, reject mutations, and cross-check local Z3 answers."""
import collections
import hashlib
import json
import os
import pathlib as p
import re
import subprocess
import sys
here = p.Path.cwd()
runner = ["lake","env","lean","--run","Phase0CheckedBoolSMTRun.lean","verify"]
environment = dict(os.environ)
environment["PATH"] = sys.argv[2]+"/bin:"+environment["PATH"]
def verify(files, expect=True):
    args=[]
    for path,proof in files:args.extend([str(path),str(proof)])
    result=subprocess.run(runner+args,cwd=sys.argv[1],env=environment,text=True,
                          stdout=subprocess.PIPE,stderr=subprocess.STDOUT,check=False)
    if expect:
        assert result.returncode==0,result.stdout
    else:
        assert result.returncode!=0 and ("Unverified query or certificate" in result.stdout or
                                        "Certificate JSON invalid" in result.stdout or
                                        "Certificate does not match checked schema" in result.stdout),result.stdout
    return result.stdout
fixtures=sorted((here/"fixtures").glob("*.smt2"))
proofs=[(q,q.with_suffix(".cert.json")) for q in fixtures]
expected={}
for line in (here/'generate.log').read_text().splitlines():
    if (m:=re.fullmatch(r'([a-z0-9-]+) (sat|unsat)',line)):expected[m[1]]=m[2]
assert len(fixtures)==len(expected)==12
validator=verify(proofs)
statuses=re.findall(r"^checked (SAT model|UNSAT certificate)$",validator,re.M)
assert len(statuses)==12,(validator,statuses)
assert [s.startswith("SAT") for s in statuses]==[expected[q.stem]=="sat" for q in fixtures]
print("Lean re-read and independently checked corpus:",collections.Counter(statuses),flush=True)
(here/"verify-files.log").write_text(validator)

z={}
exec((here.parent/'check_relation_population.py').read_text().split('def op(',1)[0],z)
print("Separate solver replay Z3",z["version"],flush=True)
for script,cert in proofs:
    raw=script.read_bytes()
    z['run'](z['ctx'],b'(reset)\n')
    r=z['run'](z['ctx'],raw).decode().strip()
    assert r==expected[script.stem],(script,r)
    print(r, hashlib.sha256(raw).hexdigest(), hashlib.sha256(cert.read_bytes()).hexdigest(),script.name,flush=True)

tamper=here/"mutations"
tamper.mkdir(exist_ok=True)
unsat=here/"fixtures"/"boolean-excluded-middle-refutation.smt2"
ucert=unsat.with_suffix(".cert.json")
sat=here/"fixtures"/"sem005-known-positive-only-model.smt2"
scert=sat.with_suffix(".cert.json")
def mutated_query(name, mutate, q=unsat, cert=ucert):
    old=q.read_bytes();new=mutate(old)
    assert old!=new
    a=tamper/(name+".smt2")
    a.write_bytes(new)
    verify([(a,cert)],False)
    print("rejected query mutation:",name,flush=True)
def mutated_cert(name, ev, q, cert):
    a=tamper/(name+".cert.json")
    j=json.loads(cert.read_text())
    j["evidence"]=ev
    a.write_text(json.dumps(j)+"\n")
    verify([(q,a)],False)
    print("rejected certificate mutation:",name,flush=True)
mutated_query("different-assertion",lambda b:b.replace(b"(not (or v0 (not v0)))",b"(or v0 (not v0))"))
mutated_query("trailing-command",lambda b:b+b"(reset)\n")
mutated_query("noncanonical-extra-space",lambda b:b.replace(b"(assert ",b"(assert   "))
mutated_query("undeclared-variable",lambda b:b.replace(b"(not v0)",b"(not v9)"))
mutated_query("invalid-utf8",lambda b:b"\xff"+b)
mutated_cert("unknown-leaf",{"unsat":"closed"},unsat,ucert)
mutated_cert("repeated-branch",{"unsat":{"split":[0,{"split":[0,"closed","closed"]},"closed"]}},unsat,ucert)
mutated_cert("missing-branch",{"unsat":{"split":[0,"closed"]}},unsat,ucert)
mutated_cert("wrong-model",{"sat":[True,False,False]},sat,scert)
mutated_cert("short-model",{"sat":[True,True]},sat,scert)
print("PASS: exact file replay and 10 negative mutations")
