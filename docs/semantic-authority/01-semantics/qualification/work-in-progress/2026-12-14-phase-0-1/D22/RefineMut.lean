import Readback
namespace UIF.RefineMut
open Shared Mut
set_option autoImplicit false

-- Check the identity of the selected grant only. Unrelated history remains
-- unconstrained. The detached admission and independent audit anchor recovery.
def guard (f : Frame) (m : Common.Model) : Bool :=
  let y := m.mutation
  let d := m.del
  decide ((y.grants.filter (fun g => decide (g.id = f.authority))).length = 1 ∧
    y.board.root ≠ f.target ∧ y.board.seed.delegated = false ∧
    f.prior ∈ d.priorAdmissions ∧ Del.permit f .admit ∈ d.grants ∧
    Del.credit f d.order d.criterion d.audit = true ∧ Del.admission f ∈ d.admissions)

def commit (f : Frame) (y : Model) (done : Bool) :=
  ∃ r, settle f y done = some r ∧ r.decision = .committed

theorem commitIff (f : Frame) (y : Model) (done : Bool) :
    commit f y done ↔ done = true ∧ check f y y.head = true := by
  cases done <;> cases h : check f y y.head <;> simp [commit,settle,h]

def conform (f : Frame) (y : Model) :=
  ∃ d ∈ y.catalogue, resolves y = [d] ∧ d.issuerEdition = f.prior ∧
    d.published ≤ f.valid ∧ d.action = y.intent.action ∧ d.subjectType = y.intent.vehicleType ∧
    d.source = y.intent.oldState ∧ d.goal = y.intent.newState ∧ d.effect = y.intent.change ∧
    y.intent.oldState.dimension = y.intent.newState.dimension ∧
    y.reading.vehicle = y.intent.before ∧ y.reading.first ≤ f.valid ∧ f.valid < y.reading.stop ∧
    y.reading.recorded ≤ f.known ∧ d.minimumReading ≤ y.reading.amount ∧
    y.reading.loads ≠ [] ∧ ∀ load ∈ y.reading.loads, load ≤ d.maxLoad

theorem beforeWrite (f : Frame) (y : Model) (done : Bool) (yes : commit f y done) :
    conform f y := by
  have pass := ((commitIff ..).mp yes).2
  simp only [check,Bool.and_eq_true_iff] at pass
  have defined := pass.1.1.1.2
  unfold definitionOK at defined
  split at defined
  · rename_i d row
    have mem : d ∈ resolves y := by rw [row];simp
    obtain ⟨decl,act⟩ := List.mem_filter.mp mem
    obtain ⟨kind,old,new,same,intent,subject,lo,hi,time,prior,pub,min,live,all⟩ :=
      of_decide_eq_true defined
    exact ⟨d,decl,row,prior,pub,of_decide_eq_true act,kind,old,new,intent,by rw [← old,← new,same],
      subject,lo,hi,time,min,live,all⟩
  · contradiction

theorem writeAuthority (f : Frame) (y : Model) (done : Bool) (yes : commit f y done) :
    y.intent.before = f.prior ∧ y.intent.before = y.head ∧ y.intent.after = f.target ∧
    y.intent.fence = y.fence ∧ y.intent.available = y.slots.count true ∧
    0 < y.intent.available ∧ 0 < y.ordinal ∧
    ∃ g ∈ y.grants, g.id = f.authority ∧ g.id ∉ y.revoked ∧ g.issuer = f.prior ∧
      g.root = y.board.root ∧ g.principal = f.actor ∧ g.action = f.operation ∧
      g.scope = f.scope ∧ g.first ≤ f.valid ∧ f.valid < g.stop := by
  have pass := ((commitIff ..).mp yes).2
  simp only [check,Bool.and_eq_true_iff,List.any_eq_true] at pass
  obtain ⟨⟨⟨⟨pin,_⟩,_⟩,g,mem,perm⟩,cur⟩ := pass
  obtain ⟨_,_,_,id,op,base,next,_⟩ := of_decide_eq_true pin
  obtain ⟨head,_,version,avail,free,num⟩ := of_decide_eq_true cur
  obtain ⟨ref,held,issuer,root,who,act,sc,lo,hi⟩ := of_decide_eq_true perm
  exact ⟨base,head,next,version,avail,free,num,g,mem,ref.trans id,held,issuer,root,who,act.trans op,sc,lo,hi⟩

-- Compare an offered receipt against a newly computed disposition and
-- the separately held copy. The submitted list cannot drive settlement.
def validate (f : Frame) (y : Model) (done : Bool) (r : Receipt) :=
  decide (settle f y done = some r ∧ r ∈ y.detached ∧
    (y.detached.map fun t => (t.operation,t.ordinal)).Nodup)

theorem noFabrication (f : Frame) (y : Model) (done : Bool) (r : Receipt)
    (ok : validate f y done r = true) :
    done = true ∧ ((r.decision = .committed ↔ check f y y.head = true) ∧
      (r.decision = .rejected → r.afterHead = y.head ∧ r.added = [] ∧ r.retired = [])) := by
  have result := (of_decide_eq_true ok).1
  cases done <;> cases h : check f y y.head <;> simp [settle,h] at result <;>
    subst r <;> simp

theorem originOfEffect (f : Frame) (y : Model) (op : Key) (n : Nat) (e : Effect)
    (report : effect f y op n = e) (definite : e ≠ .unresolved) :
    ∃ r ∈ y.external, r.operation = op ∧ r.ordinal = n ∧ r.evidence = f.evidence ∧
      r.recorded ≤ f.known ∧ r.result = e ∧
      ∀ t ∈ y.external, t.operation = op → t.ordinal = n → t.evidence = f.evidence →
        t.recorded ≤ f.known → t = r := by
  simp only [effect] at report
  split at report
  · rename_i r unique
    have mem : r ∈ y.external.filter (fun a => decide (a.operation = op ∧ a.ordinal = n ∧
      a.evidence = f.evidence ∧ a.recorded ≤ f.known)) := by rw [unique];simp
    obtain ⟨row,sel⟩ := List.mem_filter.mp mem
    obtain ⟨a,b,c,d⟩ := of_decide_eq_true sel
    refine ⟨r,row,a,b,c,d,report,?_⟩
    intro t ht action ordinal evidence known
    have occ : t ∈ y.external.filter (fun a => decide (a.operation = op ∧ a.ordinal = n ∧
      a.evidence = f.evidence ∧ a.recorded ≤ f.known)) :=
        List.mem_filter.mpr ⟨ht,decide_eq_true ⟨action,ordinal,evidence,known⟩⟩
    rw [unique] at occ; exact List.mem_singleton.mp occ
  · exact (definite report.symm).elim

def duty (f : Frame) (m : Common.Model) (n : Nat) : Prop :=
  let y := m.mutation
  match n with
  | 1 => Mut.duty 1 f y ∧
      (∀ other : Model, other.catalogue = y.catalogue → other.intent.action = y.intent.action →
        resolves other = resolves y) ∧
      ∀ other : Model, resolves other = [] → ¬ commit f other true
  | 2 => conform f y ∧
      (∀ other : Model, ∀ done, commit f other done → conform f other) ∧
      (∀ other : Model, other.intent.oldState.dimension ≠ other.intent.newState.dimension →
        ¬commit f other true) ∧
      ∀ other : Model, ∀ d, resolves other = [d] →
        (∃ load ∈ other.reading.loads, d.maxLoad < load) → ¬commit f other true
  | 4 => Mut.duty 4 f y ∧
      (∃ g ∈ y.grants, permits f y g = true ∧
        ∀ t ∈ y.grants, t.id = f.authority → t = g) ∧
      (∀ other : Model, other.head = y.intent.after → other.intent.before = y.intent.before →
        ¬commit f other true) ∧
      ∀ other : Model, (other.intent.fence ≠ other.fence ∨
        other.intent.available ≠ other.slots.count true ∨ ∀ g ∈ other.grants, permits f other g = false) →
        ¬commit f other true
  | 5 => Mut.duty 5 f y ∧
      (∃ r, validate f y true r = true ∧ r.decision = .committed ∧
        ∀ t, validate f y true t = true → t = r) ∧
      ∀ other : Model, ∀ done r, (done = false ∨ check f other other.head = false) →
        r.decision = Decision.committed → validate f other done r = false
  | 6 => Mut.duty 6 f y ∧
      (∀ rows, commit f {y with external := rows} true) ∧
      (∀ rows e, effect f {y with external := rows} f.operation y.ordinal = e →
        e ≠ .unresolved → ∃ r ∈ rows, r.operation = f.operation ∧ r.ordinal = y.ordinal ∧
          r.evidence = f.evidence ∧ r.recorded ≤ f.known ∧ r.result = e)
  | 7 => Mut.duty 7 f y ∧ Del.promote f m.del = f.target ∧
      (∀ rows r op base n, settle f y true = some r →
        retry f {y with external := rows} r op base n = true →
        base = Del.promote f m.del ∧ n = y.ordinal + 1 ∧ n ≤ y.board.retryMax ∧
          effect f {y with external := rows} r.operation r.ordinal = .absent) ∧
      (∀ rows r op base log, r ∈ log.originals →
        reverseAllowed f {y with external := rows} r op base = true →
        let result := reverseStep f {y with external := rows} r op base log
        result.originals = log.originals ∧ (op,r.operation,r.ordinal) ∈ result.reversals ∧
          op ≠ r.operation ∧ (effect f {y with external := rows} r.operation r.ordinal = .achieved ∨
          effect f {y with external := rows} r.operation r.ordinal = .partialResult))
  | 8 => Mut.duty 8 f y ∧ y.board.root ≠ f.target ∧ bootstrap y.board y.board.seed = true ∧
      (∀ seed, seed.delegated = true ∨ seed ≠ y.board.seed → bootstrap y.board seed = false) ∧
      ∀ sub : Review, sub.profile ≠ f.profile ∨ sub.root ≠ y.board.root →
        ¬commit f {y with submitted := sub} true
  | _ => True

theorem derive (f : Frame) (m : Common.Model) (v : Common.Valid f m)
    (ok : guard f m = true) (n : Nat) : duty f m n := by
  have good := v.mutation.1
  have yes := (commitIff ..).mpr ⟨rfl,good⟩
  obtain ⟨one,root,seed,old,grant,credit,admission⟩ := of_decide_eq_true ok
  have casesN : n = 1 ∨ n = 2 ∨ n = 4 ∨ n = 5 ∨ n = 6 ∨ n = 7 ∨ n = 8 ∨
      n = 0 ∨ n = 3 ∨ ∃ k, n = k + 9 := by
    have big : n ≥ 9 → ∃ k, n = k + 9 := fun _ => ⟨n-9,by omega⟩
    by_cases h : n ≥ 9
    · repeat right
      exact big h
    · omega
  rcases casesN with rfl|rfl|rfl|rfl|rfl|rfl|rfl|rfl|rfl|⟨k,rfl⟩
  · refine ⟨Common.deriveMUT001 f m v,?_,?_⟩
    · intro other cat op
      simp [resolves,cat,op]
    · intro other no accepted
      obtain ⟨_,_,found,_⟩ := beforeWrite _ _ _ accepted
      rw [no] at found
      contradiction
  · refine ⟨beforeWrite _ _ _ yes,beforeWrite f,?_,?_⟩
    · intro other ne accepted
      obtain ⟨_,_,_,_,_,_,_,_,_,_,same,_⟩ := beforeWrite _ _ _ accepted
      exact ne same
    · intro other d unique violated accepted
      obtain ⟨decl,_,matchDecl,_,_,_,_,_,_,_,_,_,_,_,_,_,_,all⟩ := beforeWrite _ _ _ accepted
      have eq : decl = d := by simpa [unique] using matchDecl.symm
      subst decl
      obtain ⟨p,hp,gt⟩ := violated
      exact Nat.not_lt_of_ge (all p hp) gt
  · have prior := Common.deriveMUT004 f m v
    refine ⟨prior,?_,?_,?_⟩
    · obtain ⟨coord,_,_,⟨g,mg,perm⟩,_⟩ := governing _ _ v.mutation
      have pin := (of_decide_eq_true coord).2.2.2.1
      have id := (of_decide_eq_true perm).1.trans pin
      refine ⟨g,mg,perm,?_⟩
      intro t mt ht
      have member : t ∈ m.mutation.grants.filter (fun g => decide (g.id = f.authority)) :=
        List.mem_filter.mpr ⟨mt,decide_eq_true ht⟩
      have current : g ∈ m.mutation.grants.filter (fun g => decide (g.id = f.authority)) :=
        List.mem_filter.mpr ⟨mg,decide_eq_true id⟩
      obtain ⟨x,eq⟩ := List.length_eq_one_iff.mp one
      rw [eq] at member current
      exact (List.mem_singleton.mp member).trans (List.mem_singleton.mp current).symm
    · intro other head expected accepted
      have pass := ((commitIff ..).mp accepted).2
      rw [head,prior.2.2.2 _ expected] at pass
      contradiction
    · intro other failure accepted
      obtain ⟨_,_,_,fence,slots,_⟩ := writeAuthority _ _ _ accepted
      rcases failure with bad | bad | bad
      · exact bad fence
      · exact bad slots
      · have pass := ((commitIff ..).mp accepted).2
        simp only [check,Bool.and_eq_true_iff,List.any_eq_true] at pass
        obtain ⟨g,mem,good⟩ := pass.1.2
        rw [bad g mem] at good
        contradiction
  · have witness := Common.deriveMUT005 f m v
    refine ⟨witness,?_,?_⟩
    · obtain ⟨r,mem,got,pos,_⟩ := witness
      refine ⟨r,decide_eq_true ⟨got,mem,v.mutation.2.1⟩,pos,?_⟩
      intro t pass
      exact Option.some.inj ((of_decide_eq_true pass).1.symm.trans got)
    · intro other done r rejected committed
      apply Bool.eq_false_iff.mpr
      intro pass
      obtain ⟨finished,proved,_⟩ := noFabrication _ _ _ _ pass
      rcases rejected with no|no
      · simp [no] at finished
      · have both := proved.mp committed
        simp [no] at both
  · refine ⟨Common.deriveMUT006 f m v,fun _ => (commitIff ..).mpr ⟨rfl,good⟩,?_⟩
    intro rows e eq defn
    obtain ⟨r,mem,action,num,evidence,time,result,_⟩ := originOfEffect _ _ _ _ _ eq defn
    exact ⟨r,mem,action,num,evidence,time,result⟩
  · have admitted := (Common.deriveDEL007 f m v).1.mpr ⟨old,grant,credit,admission⟩
    refine ⟨Common.deriveMUT007 f m v,admitted,?_,?_⟩
    · intro rows r op base n settled permitted
      obtain ⟨q,_,eq,_,_,num,_,_,target,_⟩ := Common.deriveMUT005 f m v
      have same := Option.some.inj (settled.symm.trans eq)
      subst r
      obtain ⟨action,held,ordinal,bound,_,_,absence⟩ := of_decide_eq_true permitted
      exact ⟨held.trans (target.trans admitted.symm),by rw [ordinal,num],bound,
        by rw [← action];exact absence⟩
    · intro rows r op base log saved perm
      obtain ⟨_,ne,_,_,_,seen⟩ := of_decide_eq_true perm
      simp [reverseStep,saved,perm,ne,seen]
  · have prior := Common.deriveMUT008 f m v
    refine ⟨prior,root,decide_eq_true ⟨rfl,seed⟩,?_,?_⟩
    · intro submission denied
      apply Bool.eq_false_iff.mpr
      intro auth
      obtain ⟨same,initial⟩ := of_decide_eq_true auth
      rcases denied with delegated | neq
      · simp [delegated] at initial
      · exact neq same
    · intro sub changed accepted
      have pass := ((commitIff ..).mp accepted).2
      simp only [check,Bool.and_eq_true_iff] at pass
      have pin := (of_decide_eq_true pass.1.1.1.1).2.1
      obtain ⟨profile,anchor,_⟩ := of_decide_eq_true pass.1.1.2
      exact changed.elim (fun bad => bad (profile.trans pin)) (fun bad => bad anchor)
  · trivial
  · trivial
  · trivial

theorem live : guard frame Common.demo = true := by decide +kernel
open Mut.Example
def doubled : Common.Model :=
  {Common.demo with mutation := {Mut.demo with grants := Mut.demo.grants ++ Mut.demo.grants}}
def unadmitted : Common.Model :=
  {Common.demo with del := {Del.demo with admissions := []}}

theorem separates :
    Common.Valid frame doubled ∧ guard frame doubled = false ∧
    Common.Valid frame unadmitted ∧ guard frame unadmitted = false := by
  have v : Mut.Valid frame doubled.mutation := ⟨by decide,by decide,received,by decide,by decide⟩
  have d : Del.Valid frame unadmitted.del := by unfold Del.Valid;decide +kernel
  exact ⟨{Common.live with mutation := v},by decide +kernel,
    {Common.live with del := d},by decide +kernel⟩

def absent := {Mut.demo with external := [⟨frame.operation,1,frame.evidence,14,.absent⟩]}
def observed := {Mut.demo with external := [⟨frame.operation,1,frame.evidence,14,.achieved⟩]}
def compensator : Key := ⟨1,40,1⟩

theorem controls :
    validate frame Mut.demo true received = true ∧
    validate frame Mut.demo false received = false ∧
    validate frame {Mut.demo with catalogue := []} true received = false ∧
    validate frame {Mut.demo with reading := {Mut.demo.reading with loads := [11]}} true received = false ∧
    validate frame {Mut.demo with fence := 9} true received = false ∧
    validate frame {Mut.demo with revoked := [frame.authority]} true received = false ∧
    validate frame Mut.demo true {received with added := []} = false ∧
    retry frame Mut.demo received frame.operation frame.target 2 = false ∧
    retry frame absent received frame.operation frame.target 2 = true ∧
    (reverseStep frame observed received compensator frame.target ⟨[received],[]⟩).originals = [received] ∧
    (reverseStep frame observed received compensator frame.target ⟨[received],[]⟩).reversals =
      [(compensator,frame.operation,1)] ∧
    validate frame {Mut.demo with submitted := {Mut.demo.submitted with profile := frame.target}}
      true received = false ∧
    bootstrap Mut.demo.board {seed with delegated := true} = false := by decide +kernel
end UIF.RefineMut
#print axioms UIF.RefineMut.commitIff
#print axioms UIF.RefineMut.beforeWrite
#print axioms UIF.RefineMut.writeAuthority
#print axioms UIF.RefineMut.noFabrication
#print axioms UIF.RefineMut.originOfEffect
#print axioms UIF.RefineMut.derive
#print axioms UIF.RefineMut.live
#print axioms UIF.RefineMut.separates
#print axioms UIF.RefineMut.controls
