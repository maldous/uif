from pathlib import Path
import sys,subprocess
w=Path(sys.argv[1])
def solve(p):return subprocess.check_output(['z3',str(p)],text=True).splitlines()
for k,v in [('definitions','sat'),('counterexample','unsat')]:
 assert solve('inputs/greenfield-slice-'+k+'.smt2')==[v]
 print("C41",k,v)
q=['(set-logic QF_BV)']
flags='opposed noAdmission orphan noTests partition duplicateReading missingFile revoked expired reverseOrder absentRow selfRegistrar'.split()
for i,name in enumerate(flags):
 q.append(f'(define-fun {name} ((x (_ BitVec 12))) Bool (= ((_ extract {i} {i}) x) #b1))')
q+=['''(define-fun admission ((x (_ BitVec 12))) Bool
 (not (or (missingFile x) (revoked x) (expired x))))
(define-fun profile ((x (_ BitVec 12))) Bool
 (not (or (opposed x) (noAdmission x) (orphan x) (noTests x) (partition x) (duplicateReading x))))
(define-fun joined ((x (_ BitVec 12))) Bool (and (admission x) (profile x)))
(define-fun access ((x (_ BitVec 12))) Bool (not (or (absentRow x) (selfRegistrar x))))
(define-fun positive ((x (_ BitVec 12))) Bool (and (joined x) (access x)))''']
rows=(w/'decisions.tsv').read_text().splitlines()
assert len(rows)==4096
counts=[0]*5
names=['admission','profile','joined','access','positive']
for i,row in enumerate(rows):
 n,*bits=row.split()
 assert int(n)==i and len(bits)==5 and set(bits)<={'true','false'}
 terms=[]
 for j,(name,b) in enumerate(zip(names,bits)):
  counts[j]+=b=='true'
  terms.append(f'(distinct ({name} (_ bv{i} 12)) {b})')
 q+=['(push 1)','(assert (or '+' '.join(terms)+'))','(check-sat)','(pop 1)']
q.append('(declare-const x (_ BitVec 12))')
projections=['(positive x)','(and (admission x) (not (profile x)))','(and (joined x) (not (access x)))',
 '(and (joined x) (opposed x))','(and (joined x) (missingFile x))','(and (joined x) (revoked x))',
 '(and (positive x) (not (access x)))','(or '+' '.join(f'(distinct ({n} x) ({n} (bvxor x (_ bv512 12))))' for n in names)+')']
for p in projections:q+=['(push 1)',f'(assert {p})','(check-sat)','(pop 1)']
dest=w/'claims.smt2'
dest.write_text('\n'.join(q)+'\n')
assert counts==[512,64,8,1024,2],counts
assert solve(dest)==['unsat']*4096+['sat']*3+['unsat']*5
print('4096/4096 five-way comparisons agree with Z3',dict(zip(names,counts)))
print('8 projections matched. 3 SAT and 5 UNSAT. No static source facts inferred from this family.')
