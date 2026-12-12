"""Pin the catalogue and derive Phase 0 coverage denominators; never close a warrant."""
import hashlib,json,sys
from pathlib import Path
p=Path(__file__).parent
raw=(p/'cat.json').read_bytes()
if hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()!='5536de6da12f7cb0d86d8ce1dbf2e33ea11dd3e0':
 raise SystemExit('unexpected RC4.2 catalogue blob')
c=json.loads(raw);r=json.loads((p/'reg.json').read_text())
axes={
 'operator': (c['operatorSignatures'],r['operators'],'code','fullDenotation'),
 'contract': (c['contracts'],r['contracts'],'id','completeWarrant'),
 'requirement': (c['requirements'],r['requirements'],'id','parentWarrant')}
result={}
for k,(actual,registered,key,state) in axes.items():
 a={row[key]:row for row in actual}; b={row[key]:row for row in registered}
 if len(a)!=len(actual) or len(b)!=len(registered) or tuple(a)!=tuple(b):
  raise SystemExit(f'missing, extra, duplicate or reordered {k} in register')
 result[k]={'expected':len(a),'rows':[{key:i,'registerStatus':b[i][state]} for i in a]}
result['integrated']=r['integratedResults']
print(json.dumps(result,indent=2,sort_keys=True))
LEAN_HEAD="""import Init
set_option maxRecDepth 8192
set_option maxHeartbeats 2000000
namespace UIF.BootstrapCoverage
inductive Kind where | op | contract | parent
  deriving DecidableEq, Repr
structure Key where
  kind : Kind
  id : String
  deriving DecidableEq, Repr
def operatorKeys : List Key := %s
def contractKeys : List Key := %s
def parentKeys : List Key := %s
def fullScope := operatorKeys ++ contractKeys ++ parentKeys
"""
def lk(kind,rows,key):
 return '[' + ','.join('⟨.'+kind+','+json.dumps(x[key])+ '⟩' for x in rows) + ']'
(p/'CatalogueCensus.lean').write_text(LEAN_HEAD%(lk('op',c['operatorSignatures'],'code'),lk('contract',c['contracts'],'id'),lk('parent',c['requirements'],'id'))+'''
theorem exactSize : fullScope.length = 138 := by decide
theorem exactCensus : fullScope.Nodup := by decide
theorem counts : operatorKeys.length = 35 ∧ contractKeys.length = 51 ∧ parentKeys.length = 52 := by decide

/-- Checked mathematical rows only. The independently chosen meaning of checked
    is a premise. Candidate-supplied evidence does not choose fullScope. -/
def covered (checked : Key → Bool) : Bool := fullScope.all checked

theorem coverageIff (checked : Key → Bool) :
    covered checked = true ↔ ∀ k ∈ fullScope, checked k = true := by
  simp [covered, List.all_eq_true]

theorem cannotOmit (checked : Key → Bool) (k : Key) (hk : k ∈ fullScope)
    (missing : checked k = false) : covered checked = false := by
  cases h : covered checked
  · rfl
  · have ht := (coverageIff checked).mp h k hk
    simp [missing] at ht

/-- Valid prospective slice, not a complete Phase 0 certificate. -/
example : covered (fun k => decide (k = ⟨.parent,"SEM-005"⟩)) = false := by decide

#print axioms exactSize
#print axioms exactCensus
#print axioms counts
#print axioms coverageIff
#print axioms cannotOmit
end UIF.BootstrapCoverage
''')
