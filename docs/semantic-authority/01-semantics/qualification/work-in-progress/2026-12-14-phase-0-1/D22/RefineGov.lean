import Readback
namespace UIF.RefineGov
open Shared Gov
set_option autoImplicit false

-- One prior-authority evolution. Distinct exact issuer and candidate
-- identities are checked at the scope independently of the package.
def guard (f : Frame) (m : Common.Model) :=
  decide (f.authority ≠ f.target ∧ m.gov.replica.livePartition = m.room.scope)

def review (f : Frame) (held offered : Gov.Model) (kind : Package) :=
  decide (offered.origins.Perm held.origins ∧ offered.profile = held.profile ∧
    offered.manifest = held.manifest ∧ offered.registry.Perm held.registry ∧
    offered.assessments.Perm held.assessments ∧ offered.evidence.Perm held.evidence ∧
    offered.grant = held.grant ∧ offered.reviews.Perm held.reviews) &&
    promote f offered kind

def replica (f : Frame) (held offered : Replica) (license : Option Grant) :=
  decide (license = some (grantAt f) ∧ offered.required.Perm held.required ∧
    offered.allowedDeviation.Perm held.allowedDeviation ∧
    offered.livePartition = held.livePartition) && replicaOK f offered

theorem unchanged (f : Frame) (base : Gov.Model) (submitted : List Evidence) :
    (report f {base with evidence := submitted}).map Prod.fst = base.origins := by
  simp [report,Function.comp_def]

theorem matching (f : Frame) (x : Gov.Model) (o : Origin) (a : Assessment)
    (mem : a ∈ verdicts f x o) :
    a ∈ x.assessments ∧ a.claim = o.claim ∧ a.spec = o.spec ∧ a.target = f.target ∧
    ∃ e ∈ x.evidence, e.id = a.evidence ∧ e.criterion = o.spec ∧
      e.claim = o.claim ∧ e.target = f.target ∧ verified f x o e = true := by
  obtain ⟨raw,entry⟩ := List.mem_filter.mp mem
  obtain ⟨pin,ev⟩ := Bool.and_eq_true_iff.mp entry
  obtain ⟨cl,sp,tg,_⟩ := of_decide_eq_true pin
  obtain ⟨e,he,sat⟩ := List.any_eq_true.mp ev
  obtain ⟨id,v⟩ := Bool.and_eq_true_iff.mp sat
  obtain ⟨_,t,_,_,s,c,_⟩ := of_decide_eq_true v
  exact ⟨raw,cl,sp,tg,e,he,beq_iff_eq.mp id,s,c,t,v⟩

theorem certified (f : Frame) (x : Gov.Model) (o : Origin) (flag : Bool)
    (rel : relief f x o flag = true) :
    ∃ r ∈ x.reliefs, r.claim = o.claim ∧ r.spec = o.spec ∧ r.target = f.target ∧
      r.authority = f.authority ∧ r.context = f.context ∧ f.valid < r.expires ∧
      r.exception = flag ∧
      ∃ e ∈ x.evidence, e.id = r.evidence ∧ verified f x o e = true := by
  obtain ⟨r,mem,check⟩ := List.any_eq_true.mp rel
  obtain ⟨pin,ev⟩ := Bool.and_eq_true_iff.mp check
  obtain ⟨cl,sp,t,auth,ctx,expires,k⟩ := of_decide_eq_true pin
  obtain ⟨e,he,sat⟩ := List.any_eq_true.mp ev
  obtain ⟨id,v⟩ := Bool.and_eq_true_iff.mp sat
  exact ⟨r,mem,cl,sp,t,auth,ctx,expires,k,e,he,beq_iff_eq.mp id,v⟩

theorem acceptedRow (f : Frame) (x : Gov.Model) (o : Origin) (mem : o ∈ x.origins)
    (ap : o.applies = true) (yes : accepted f x = true) :
    ∃ a, verdicts f x o = [a] ∧ a.agrees = true := by
  have all := (of_decide_eq_true (Bool.and_eq_true_iff.mp yes).1).2.2
  exact (passIff _ _ _ ap).mp (all o mem)

theorem adverse (f : Frame) (x : Gov.Model) (o : Origin) (mem : o ∈ x.origins)
    (ap : o.applies = true) (a : Assessment) (held : a ∈ verdicts f x o)
    (failed : a.agrees = false) :
    accepted f x = false ∧ status f x o ≠ .excluded ∧ a ∈ x.assessments := by
  refine ⟨Bool.eq_false_iff.mpr ?_,fun ex => Bool.false_ne_true
    (((reliefLaw _ _ _).1 ex).1.symm.trans ap),(matching _ _ _ _ held).1⟩
  intro ok
  obtain ⟨b,one,yes⟩ := acceptedRow _ _ _ mem ap ok
  rw [one,List.mem_singleton] at held
  rw [held,yes] at failed
  contradiction

-- An altered package cannot supply its own applicability or drop an old
-- review. The common records remain the independent comparison population.
theorem preserved (f : Frame) (x y : Gov.Model) (kind : Package)
    (h : sound f) (ok : review f x y kind = true) :
    y.origins.Perm x.origins ∧ y.evidence.Perm x.evidence ∧
      y.reviews.Perm x.reviews ∧ y.grant = grantAt f ∧ accepted f y = true := by
  obtain ⟨pins,pass⟩ := Bool.and_eq_true_iff.mp ok
  obtain ⟨orig,_,_,_,_,ev,_,reviews⟩ := of_decide_eq_true pins
  have yes : accepted f y = true := by
    cases kind with
    | governance => rw [sameGate f y h] at pass;exact pass
    | operational => exact pass
  exact ⟨orig,ev,reviews,(of_decide_eq_true (Bool.and_eq_true_iff.mp yes).1).1,yes⟩

def duty (f : Frame) (m : Common.Model) (n : Nat) : Prop :=
  let g := m.gov
  match n with
  | 1 => (∀ o ∈ g.origins, ∀ t ∈ subjects o, t ∈ g.registry) ∧
      (∀ es, (report f {g with evidence := es}).map Prod.fst = g.origins) ∧
      (∀ o ∈ g.origins, o.applies = true →
        (o,Status.missing) ∈ report f {g with evidence := []}) ∧
      ∀ y k, review f g y k = true → ∀ o ∈ g.origins, o ∈ y.origins
  | 2 => ∀ o ∈ g.origins, o.applies = true →
      (∃ a ∈ g.assessments, a.spec = o.spec ∧ a.claim = o.claim ∧
         (⟨.requirement,o.obligation⟩ : Typed) ∈ g.registry ∧
         ∃ e ∈ g.evidence, e.id = a.evidence ∧ e.criterion = a.spec ∧
           e.claim = a.claim ∧ e.target = f.target) ∧
      (∀ x : Gov.Model, o ∈ x.origins → (∀ a ∈ x.assessments, a.spec ≠ o.spec) →
        accepted f x = false)
  | 5 => (∃ e ∈ g.evidence, e.target = f.prior ∧
             ∀ y k, review f g y k = true → e ∈ y.evidence) ∧
      ∀ o ∈ g.origins, o.applies = true →
       (⟨f.prior,f.target,o.spec,f.assessor⟩ : Impact) ∈ g.reviews ∧
       (∃ e ∈ g.evidence, e.target = f.target ∧ e.target ≠ f.prior ∧
           verified f g o e = true) ∧
       ∀ x : Gov.Model, o ∈ x.origins → (∀ e ∈ x.evidence, e.target = f.prior) →
          accepted f x = false
  | 6 => replica f g.replica g.replica (some g.grant) = true ∧
       g.replica.authority = m.room.consent.id ∧ g.replica.livePartition = m.room.scope ∧
       m.room.report.closing = m.room.report.replica ∧
       ∀ r l, replica f g.replica r l = true →
        l = some (grantAt f) ∧ r.authority = f.authority ∧ r.scope = f.scope ∧
        r.livePartition ≠ r.copyPartition ∧
        (∀ k ∈ g.replica.required, k ∈ r.observed ∧ k ∉ r.omitted) ∧
        ∀ k ∈ r.omitted, k ∈ g.replica.allowedDeviation
  | 7 => (∀ x o, status f x o = .excluded →
       o.applies = false ∧ ∃ r ∈ x.reliefs, r.authority = f.authority ∧
         r.exception = false ∧ ∃ e ∈ x.evidence, e.id = r.evidence ∧ verified f x o e = true) ∧
      (∀ x o, status f x o = .excusedFailure →
         o.applies = true ∧ ∃ a ∈ x.assessments, a ∈ verdicts f x o ∧ a.agrees = false) ∧
      (∀ x o, o ∈ x.origins → o.applies = true → ∀ a ∈ verdicts f x o,
         a.agrees = false → accepted f x = false ∧ status f x o ≠ .excluded) ∧
      ∀ y k, review f g y k = true → ∀ o ∈ g.origins,
        o.applies = true → status f y o ≠ .excluded
  | 8 => review f g g .governance = true ∧
      (∀ x, review f g x .governance = review f g x .operational) ∧
      ∀ x k, review f g x k = true → x.grant.prior = f.prior ∧
        x.grant.prior ≠ f.target ∧ x.grant.issuer ≠ f.target ∧
        x.grant.holder ≠ f.actor ∧ x.grant.candidate = f.target ∧ x.grant.policy = f.policy
  | _ => True

theorem derive (f : Frame) (m : Common.Model) (v : Common.Valid f m)
    (ok : guard f m = true) (n : Nat) : duty f m n := by
  obtain ⟨notSelf,partition⟩ := of_decide_eq_true ok
  obtain ⟨_,_,_,_,_,_,acceptedHere,_,_,rep⟩ := v.gov
  have grant := (of_decide_eq_true (Bool.and_eq_true_iff.mp acceptedHere).1).1
  have diff : f.prior ≠ f.target :=
    fun eq => Nat.ne_of_lt v.ok.2.2.1 (congrArg Key.rev eq)
  have pin := fun y k => preserved f m.gov y k v.ok
  unfold duty
  dsimp only
  split
  · refine ⟨fun o ho => (Common.deriveGOV001 _ _ v o ho).1,unchanged _ _,?_,?_⟩
    · intro o ho ap
      have empty : List.filter (fun _ => false) m.gov.assessments = [] := by
        apply List.eq_nil_iff_forall_not_mem.mpr; simp
      exact List.mem_map.mpr ⟨o,ho,by simp [status,ap,verdicts,empty]⟩
    · exact fun y k passed _ ho => (pin y k passed).1.mem_iff.mpr ho
  · intro o ho ap
    constructor
    · obtain ⟨a,one,_⟩ := acceptedRow _ _ _ ho ap acceptedHere
      obtain ⟨ha,cl,sp,_,e,he,id,crit,q,tgt,_⟩ := matching f m.gov o a (by rw [one];simp)
      exact ⟨a,ha,sp,cl,(Common.deriveGOV001 _ _ v o ho).1 _ (by simp [subjects]),
        e,he,id,crit.trans sp.symm,q.trans cl.symm,tgt⟩
    · intro x hx unrelated
      apply Bool.eq_false_iff.mpr
      intro yes
      obtain ⟨a,one,_⟩ := acceptedRow _ _ _ hx ap yes
      obtain ⟨ha,_,sp,_⟩ := matching f x o a (by rw [one];simp)
      exact unrelated a ha sp
  · obtain ⟨⟨past,mem,old,_⟩,current⟩ := Common.deriveGOV005 _ _ v
    refine ⟨⟨past,mem,old,fun y k passed => (pin y k passed).2.1.mem_iff.mpr mem⟩,?_⟩
    intro o ho ap
    obtain ⟨reviewed,e,he,ver,ne⟩ := current o ho ap
    refine ⟨reviewed,⟨e,he,(of_decide_eq_true ver).2.1,ne,ver⟩,?_⟩
    intro x hx stale
    apply Bool.eq_false_iff.mpr
    intro yes
    obtain ⟨a,one,_⟩ := acceptedRow _ _ _ hx ap yes
    obtain ⟨_,_,_,_,src,hs,_,_,_,target,_⟩ := matching f x o a (by rw [one];simp)
    exact diff ((stale src hs).symm.trans target)
  · have auth := v.room.2.2.1.2.2.1
    obtain ⟨_,_,_,_,_,_,_,_,_,_,_,faithful,_⟩ := v.room.2.2.2.2.1
    refine ⟨by simp [replica,grant,rep],(of_decide_eq_true rep).2.1.trans auth.symm,
      partition,faithful.symm,?_⟩
    intro r l yes
    obtain ⟨pins,checked⟩ := Bool.and_eq_true_iff.mp yes
    obtain ⟨lic,req,allowed,_⟩ := of_decide_eq_true pins
    obtain ⟨_,issuer,scope,apart,_,all,omitted⟩ := of_decide_eq_true checked
    exact ⟨lic,issuer,scope,apart,fun k hk => all k (req.mem_iff.mpr hk),
      fun k hk => allowed.mem_iff.mp (omitted k hk)⟩
  · refine ⟨?_,?_,?_,?_⟩
    · intro x o ex
      obtain ⟨no,rel⟩ := (reliefLaw _ _ _).1 ex
      obtain ⟨r,mem,_,_,_,auth,_,_,flag,ev⟩ := certified _ _ _ _ rel
      exact ⟨no,r,mem,auth,flag,ev⟩
    · intro x o waived
      obtain ⟨yes,_,a,one,failed⟩ := (reliefLaw _ _ _).2 waived
      have present : a ∈ verdicts f x o := by rw [one]; simp
      exact ⟨yes,a,(matching _ _ _ _ present).1,present,failed⟩
    · intro x o mem ap a ha bad
      have no := adverse _ _ _ mem ap _ ha bad
      exact ⟨no.1,no.2.1⟩
    · intro y k acceptedY o ho ap
      obtain ⟨orig,_,_,_,yes⟩ := pin y k acceptedY
      obtain ⟨a,one,pass⟩ := acceptedRow _ _ _ (orig.mem_iff.mpr ho) ap yes
      simp [status,ap,one,pass]
  · refine ⟨?_,?_,?_⟩
    · rw [review,sameGate _ _ v.ok]; simp [promote,acceptedHere]
    · exact fun x => by rw [review,review,sameGate _ _ v.ok]
    · intro x k yes
      rw [(pin x k yes).2.2.2.1]
      exact ⟨rfl,diff,notSelf,v.ok.2.2.2.1.symm,rfl,rfl⟩
  · trivial

theorem live : guard frame Common.demo = true := by decide

theorem relabelBlocked (f : Frame) (x y : Gov.Model) (kind : Package)
    (h : sound f) (o : Origin) (real : o ∈ x.origins) (absent : o ∉ y.origins) :
    review f x y kind = false := by
  apply Bool.eq_false_iff.mpr
  exact fun ok => absent ((preserved _ _ _ _ h ok).1.mem_iff.mpr real)

def exclusion : Relief :=
  ⟨origin.claim,origin.spec,ev.id,frame.authority,frame.target,frame.context,20,false⟩
def failed : Gov.Model :=
  {Gov.demo with assessments := [{a with agrees := false}], reliefs := [exclusion]}
def changed : Gov.Model :=
  {failed with origins := [{origin with applies := false}]}
def short : Replica :=
  {Gov.demo.replica with required := [1], observed := [1]}
theorem controls :
    review frame Gov.demo Gov.demo .governance = true ∧
    review frame Gov.demo {Gov.demo with origins := []} .operational = false ∧
    accepted frame {Gov.demo with assessments := [{a with spec := frame.policy}]} = false ∧
    accepted frame {Gov.demo with evidence := [{ev with target := frame.prior}]} = false ∧
    review frame Gov.demo {Gov.demo with reviews := []} .governance = false ∧
    replicaOK frame short = true ∧
    replica frame Gov.demo.replica short (some Gov.demo.grant) = false ∧
    replica frame Gov.demo.replica Gov.demo.replica none = false ∧
    status frame failed origin = .failed ∧
    status frame {failed with reliefs := [{exclusion with exception := true}]} origin = .excusedFailure ∧
    accepted frame changed = true ∧
    review frame failed changed .governance = false ∧
    review frame Gov.demo {Gov.demo with grant := {Gov.demo.grant with prior := frame.target}}
      .governance = false ∧
    guard {frame with authority := frame.target} Common.demo = false := by decide +kernel
end UIF.RefineGov
#print axioms UIF.RefineGov.unchanged
#print axioms UIF.RefineGov.matching
#print axioms UIF.RefineGov.certified
#print axioms UIF.RefineGov.acceptedRow
#print axioms UIF.RefineGov.adverse
#print axioms UIF.RefineGov.preserved
#print axioms UIF.RefineGov.derive
#print axioms UIF.RefineGov.live
#print axioms UIF.RefineGov.relabelBlocked
#print axioms UIF.RefineGov.controls
