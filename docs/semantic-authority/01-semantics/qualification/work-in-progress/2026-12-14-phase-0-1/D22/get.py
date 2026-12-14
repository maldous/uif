from pathlib import Path
import zipfile,subprocess,sys,tempfile,hashlib,shutil
out=Path(sys.argv[1]).resolve()
z=Path('prior.zip')
assert hashlib.sha256(z.read_bytes()).hexdigest()=='2e64fb582a6cbc9b78497b548781f1dbe2bd7f30516864d661ab1e8c16feef37'
with tempfile.TemporaryDirectory() as folder:
 d=Path(folder)
 with zipfile.ZipFile(z) as root: root.extractall(d)
 for file in Path('inputs').glob('*.smt2'):assert file.read_bytes()==(d/file).read_bytes()
 subprocess.run([sys.executable,'-B','get.py',out],cwd=d,check=True)
 for file in d.glob('*.lean'):
  if file.name.startswith('Emit'):continue
  if (out/file.name).exists():assert file.read_bytes()==(out/file.name).read_bytes()
  else:shutil.copy(file,out)
 for fn in ('evidence.csv','parents.csv','actions.csv','scope.csv'):assert (d/fn).read_bytes()==(out/fn).read_bytes()
 for file in Path('.').glob('*.lean'):assert not (out/file).exists()
import csv,re
items=list(csv.DictReader((out/'parents.csv').open()))
assert len(items)==53
families={'SEM':'Sem','MUT':'Mut','WR':'Room','DEL':'Del','GOV':'Gov','OPS':'Ops'}
special={'SEM009':('ProofHistory.duty','sem009and010'),'SEM010':('ProofHistory.duty','sem009and010'),'MUT003':('ProofAuthority.duty','mut003'),'GOV003':('ProofEvidence.duty','gov003'),'GOV004':('ProofWarrant.duty','gov004'),'OPS007':('ProofGrants.joined','ops007'),'P0DISC001':('ProofRelease.duty','disc001')}
limits={'Sem':'Two revisions, single powered feature, ordered occurrences, effective migration register and grounded signed rules.',
'Mut':'One replacement, finite readings, held board, detached admission and settled attempt for recovery.',
'Room':'Exhaustive typed dependencies and classifications supplied. Two leases and two adapter variants.',
'Del':'Two task kinds, duration test, one journal operation, external review and archive, post-seed promotion.',
'Gov':'Supplied prior authority, effective typed origins and verdicts, provided scope and fidelity census.',
'Ops':'One measurement and point edit, three codecs, trusted vault and measurement source, fixed lease and money domains.'}
clauses=[];proofs=[];links=[]
earlier={r['Parent']:r for r in csv.DictReader((out/'scope.csv').open())}
with (out/'crosswalk.csv').open('w',newline='') as dest:
 w=csv.writer(dest)
 w.writerow([*items[0],'Scoped Lean proposition','Proof branch','Boundary for review'])
 for row in items:
  k=row['Parent'].replace('-','')
  if k in special:
   name,field=special[k]
   expression=f'{name} (cut a) a.held a.register a.packet'
   step='prior.'+field
   boundary=earlier[row['Parent']]['Still to substantiate within approved scope']
   pointer='Parents.derive.'+field
  else:
   group=families[k[:-3]]
   n=int(k[-3:])
   expression=f'Refine{group}.duty (cut a) a.file.model {n}'
   step=f'Refine{group}.derive _ _ b.common {group.lower()}OK {n}'
   boundary=limits[group]
   pointer=f'Refine{group}.derive {n}'
   src=Path(f'Refine{group}.lean').read_text()
   assert f'#print axioms UIF.Refine{group}.derive' in src and re.search(r'\|\s*'+str(n)+r'\s*=>',src.split('def duty',1)[1].split('theorem derive',1)[0])
  w.writerow([*row.values(),expression,pointer,boundary])
  clauses.append('  | .'+k+' => '+expression)
  proofs.append('  | '+k+' => exact '+step)
  links.append('.'+k)
assert len(set(links))==53 and set(earlier)=={r['Parent'] for r in items if r['Parent'].replace('-','') in special}
code='import Spine\n'+''.join('import Refine'+g+'\n' for g in families.values())+'''
namespace UIF.Crosswalk
open Spine Shared

def tests (f : Frame) (m : Common.Model) :=
  RefineSem.guard f m && RefineMut.guard f m && RefineRoom.guard f m &&
    RefineDel.guard f m && RefineGov.guard f m && RefineOps.guard f m

def check (a : Trial) := accept a && tests (cut a) a.file.model

theorem checked : Catalogue.parents = ['''+', '.join(links)+'''] := rfl

def meaning (a : Trial) : Common.Parent → Prop
'''+'\n'.join(clauses)+'''

theorem derive (a : Trial) (b : Background a) (ok : check a = true)
    (p : Common.Parent) : meaning a p := by
  obtain ⟨decision,guards⟩ := Bool.and_eq_true_iff.mp ok
  have prior := Parents.derive _ _ _ _ _ decision
  simp only [tests,Bool.and_eq_true_iff] at guards
  obtain ⟨⟨⟨⟨⟨semOK,mutOK⟩,roomOK⟩,delOK⟩,govOK⟩,opsOK⟩ := guards
  cases p with
'''+'\n'.join(proofs)+'''

theorem live : check sample = true :=
  Bool.and_eq_true_iff.mpr ⟨Spine.live,by decide +kernel⟩
end UIF.Crosswalk
#print axioms UIF.Crosswalk.checked
#print axioms UIF.Crosswalk.derive
#print axioms UIF.Crosswalk.live
'''
(out/'Crosswalk.lean').write_text(code)
print('53/53 parent mappings regenerated, including 46 further scoped refinements.')
