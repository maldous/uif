import RC42FiniteVocabulary
import Phase0CheckedChoiceSources
import E67RangeRepresentation
import E67ReferenceDenotation

/- Detached typed finite classical quantifier expansion; actual range selection,
   data authority, and arbitrary catalogue/lexical AST decoding are not inferred
   by matching a roster. The preselected roster is independent input. -/
namespace UIF.Phase0CheckedFiniteQuantifier
open UIF.Phase0CheckedChoiceSMT
open UIF.Phase0CheckedChoiceSources (Choice DNF choiceExact atomic)
open UIF.Phase0CheckedAffineSMT (Row rowChecks)
open UIF.Phase0CheckedAffineSources (KInt KCondition IntegerDomain Term varDen constDen
  addDen subDen knownConditionBridge conditionDomainExact allRows frame)
open UIF.E67TypedScalar (Value strictTwo strictOne eval)
open UIF.E67FiniteQuantifiers (strictFold quantify)
open UIF.E67RangeRepresentation (RangeKind)
open UIF.E67ReferenceDenotation (Exact)

def pushInt (item : Int) (w : Nat → Int) : Nat → Int
  | 0 => item
  | i+1 => w i

def bindInt (item : Int) : KInt (n+1) → KInt n
  | .lit k => .lit k
  | .slot ⟨0,_⟩ => .lit item
  | .slot ⟨i+1,h⟩ => .slot ⟨i,by omega⟩
  | .add a b => .add (bindInt item a) (bindInt item b)
  | .sub a b => .sub (bindInt item a) (bindInt item b)

theorem bindIntDen (item : Int) (w : Nat → Int) (t : KInt (n+1)) :
    (bindInt item t).compile.den w = t.compile.den (pushInt item w) := by
  induction t with
  | lit k => simp [bindInt,KInt.compile,constDen]
  | slot i =>
    rcases i with ⟨i,hi⟩
    cases i <;> simp [bindInt,KInt.compile,constDen,varDen,pushInt]
  | add a b ha hb => simp [bindInt,KInt.compile,addDen,ha,hb]
  | sub a b ha hb => simp [bindInt,KInt.compile,subDen,ha,hb]

theorem bindIntBounds (item : Int) (w : Nat → Int) (d : IntegerDomain) (t : KInt (n+1)) :
    (bindInt item t).within w d ↔ t.within (pushInt item w) d := by
  induction t with
  | lit k => simp [bindInt,KInt.within,KInt.compile,constDen]
  | slot i =>
    rcases i with ⟨i,hi⟩
    cases i <;> simp [bindInt,KInt.within,KInt.compile,constDen,varDen,pushInt]
  | add a b ha hb =>
    simp only [bindInt,KInt.within,KInt.compile,addDen,bindIntDen,ha,hb]
  | sub a b ha hb =>
    simp only [bindInt,KInt.within,KInt.compile,subDen,bindIntDen,ha,hb]

def bindCondition (item : Int) : KCondition (n+1) → KCondition n
  | .literal b => .literal b
  | .lt a b => .lt (bindInt item a) (bindInt item b)
  | .eq a b => .eq (bindInt item a) (bindInt item b)
  | .both a b => .both (bindCondition item a) (bindCondition item b)

theorem bindConditionTruth (item : Int) (w : Nat → Int) (p : KCondition (n+1)) :
    (bindCondition item p).truth w = p.truth (pushInt item w) := by
  induction p <;> simp_all [bindCondition,KCondition.truth,bindIntDen]

theorem bindConditionBounds (item : Int) (w : Nat → Int) (d : IntegerDomain) (p : KCondition (n+1)) :
    (bindCondition item p).within w d ↔ p.within (pushInt item w) d := by
  induction p <;> simp_all [bindCondition,KCondition.within,bindIntBounds]

theorem allRowsCheck (v : Nat → Int) (rows : List Row) :
    rows.all (Row.check v) = true ↔ allRows v rows := by
  simp [List.all_eq_true,rowChecks,allRows]

theorem bindAtomic (item : Int) (w : Nat → Int) (d : IntegerDomain) (p : KCondition (n+1)) :
    atomic (bindCondition item p) d w = atomic p d (pushInt item w) := by
  have h : ((bindCondition item p).domainRows d).all (Row.check w) =
           (p.domainRows d).all (Row.check (pushInt item w)) := by
    apply Bool.eq_iff_iff.mpr
    rw [allRowsCheck,allRowsCheck,conditionDomainExact,conditionDomainExact,bindConditionBounds]
  simp only [atomic,h,knownConditionBridge,bindConditionTruth]

def bindChoice (item : Int) : Choice nb (ni+1) → Choice nb ni
  | .lit b => .lit b
  | .slot i => .slot i
  | .numeric p d => .numeric (bindCondition item p) d
  | .neg a => .neg (bindChoice item a)
  | .conj a b => .conj (bindChoice item a) (bindChoice item b)
  | .disj a b => .disj (bindChoice item a) (bindChoice item b)
  | .ite c a b => .ite (bindChoice item c) (bindChoice item a) (bindChoice item b)

theorem bindChoiceExact (item : Int) (v : Nat → Bool) (w : Nat → Int) (b : Choice nb (ni+1)) :
    (bindChoice item b).den v w = b.den v (pushInt item w) := by
  induction b <;> simp_all [bindChoice,Choice.den,bindAtomic]

inductive QuantifierCode where
  | univ | exist
  deriving DecidableEq

def lookupCode (s : String) : Option QuantifierCode :=
  if s = UIF.RC42FiniteVocabulary.forallCode then some .univ
  else if s = UIF.RC42FiniteVocabulary.existsCode then some .exist
  else none

def QuantifierCode.op : QuantifierCode → Bool → Bool → Bool
  | .univ => (· && ·)
  | .exist => (· || ·)

def QuantifierCode.unit : QuantifierCode → Bool
  | .univ => true
  | .exist => false

theorem codeComm (k : QuantifierCode) (a b : Bool) : k.op a b = k.op b a := by
  cases k <;> simp [QuantifierCode.op,Bool.and_comm,Bool.or_comm]

theorem codeAssoc (k : QuantifierCode) (a b c : Bool) : k.op (k.op a b) c = k.op a (k.op b c) := by
  cases k <;> simp [QuantifierCode.op,Bool.and_assoc,Bool.or_assoc]

def expand (k : QuantifierCode) (body : Choice nb (ni+1)) : List Int → Choice nb ni
  | [] => .lit (.known k.unit)
  | i :: is =>
    match k with
    | .univ => .conj (bindChoice i body) (expand .univ body is)
    | .exist => .disj (bindChoice i body) (expand .exist body is)

theorem expandExact (k : QuantifierCode) (body : Choice nb (ni+1)) (xs : List Int)
    (v : Nat → Bool) (w : Nat → Int) :
    (expand k body xs).den v w =
      quantify k.op k.unit true (.known xs) (fun a => body.den v (pushInt a w)) := by
  induction xs with
  | nil => rfl
  | cons a as ih =>
    cases k <;> simp only [expand,Choice.den,bindChoiceExact,QuantifierCode.op,QuantifierCode.unit,
      quantify,List.map_cons,strictFold,ite_true] at ih ⊢ <;> rw [ih]

structure RosterPin where
  anchor : Exact
  context : Exact
  baseline : Exact
  binderDomain : Exact
  viewDigest : String
  deriving DecidableEq

structure Roster where
  independent : RosterPin
  readback : RosterPin
  kind : RangeKind
  domain : IntegerDomain
  expected : List Int
  submitted : Value (List Int)
  completion : Value Unit

def validValues (d : IntegerDomain) (xs : List Int) : Prop :=
  ∀ x ∈ xs, d.min ≤ x ∧ x ≤ d.max

def wellformed (r : Roster) (xs : List Int) : Prop :=
  (r.kind = .set → xs.Nodup) ∧
    xs.all (fun x => decide (r.domain.min ≤ x ∧ x ≤ r.domain.max)) = true

instance (r : Roster) (xs : List Int) : Decidable (wellformed r xs) := by
  unfold wellformed
  infer_instance

def samePopulation (kind : RangeKind) (xs ys : List Int) : Prop :=
  match kind with
  | .ordered => xs = ys
  | .set | .bag => xs.Perm ys

instance (k : RangeKind) (xs ys : List Int) : Decidable (samePopulation k xs ys) := by
  cases k <;> unfold samePopulation <;> infer_instance

theorem wellformedReadback (r : Roster) (xs : List Int) (h : wellformed r xs) :
    UIF.E67RangeRepresentation.wellformed r.kind xs ∧ validValues r.domain xs := by
  refine ⟨?_,?_⟩
  · cases hk : r.kind <;> simp [UIF.E67RangeRepresentation.wellformed]
    exact h.1 hk
  · exact fun a ha => decide_eq_true_eq.mp (List.all_eq_true.mp h.2 a ha)

theorem populationPerm (k : RangeKind) (xs ys : List Int) (h : samePopulation k xs ys) :
    xs.Perm ys := by
  cases k
  · exact List.Perm.of_eq h
  · exact h
  · exact h

theorem populationMatchesPinned (k : RangeKind) (xs ys : List Int)
    (hx : UIF.E67RangeRepresentation.wellformed k xs)
    (hy : UIF.E67RangeRepresentation.wellformed k ys) :
    samePopulation k xs ys ↔ UIF.E67RangeRepresentation.sameRange k xs ys := by
  cases k
  · rfl
  · exact List.perm_ext_iff_of_nodup hx hy
  · rfl

def compareInputs (r : Roster) : Value Unit :=
  if r.readback ≠ r.independent then .invalid
  else match r.submitted with
    | .known xs =>
      if wellformed r r.expected ∧ wellformed r xs then
        if samePopulation r.kind xs r.expected then .known () else .unknown
      else .invalid
    | other => strictOne (fun _ => ()) other

def ready (r : Roster) : Value Unit :=
  strictTwo (fun _ _ => ()) r.completion (compareInputs r)

theorem readyExact (r : Roster) (h : ready r = .known ()) :
    r.completion = .known () ∧ r.readback = r.independent ∧ wellformed r r.expected ∧
    ∃ xs, r.submitted = .known xs ∧ wellformed r xs ∧ samePopulation r.kind xs r.expected := by
  obtain ⟨a,b,hc,hs,_⟩ := (UIF.E67TypedScalar.strictKnownIff _ _ _ _).mp h
  cases a
  cases b
  refine ⟨hc,?_⟩
  by_cases hp : r.readback = r.independent
  · cases hR : r.submitted with
    | known xs =>
      by_cases hw : wellformed r r.expected ∧ wellformed r xs
      · by_cases hm : samePopulation r.kind xs r.expected
        · exact ⟨hp,hw.1,xs,rfl,hw.2,hm⟩
        · simp [compareInputs,hp,hR,hw,hm] at hs
      · simp [compareInputs,hp,hR,hw] at hs
    | invalid | withheld | unknown | absent | notApplicable =>
      simp [compareInputs,hp,hR,strictOne] at hs
  · simp [compareInputs,hp] at hs

structure Declared (nb ni : Nat) where
  nodeKind : String
  operator : String
  roster : Roster
  -- A failed typed body elaboration is invalid even on an empty range.
  body : Option (Choice nb (ni+1))

def scopeCode (q : Declared nb ni) : Option QuantifierCode :=
  if q.nodeKind = UIF.RC42FiniteVocabulary.nodeKind then lookupCode q.operator else none

def den (q : Declared nb ni) (v : Nat → Bool) (w : Nat → Int) : Value Bool :=
  match scopeCode q, q.body with
  | some k, some body =>
    match ready q.roster with
    | .known _ =>
      quantify k.op k.unit true q.roster.submitted (fun x => body.den v (pushInt x w))
    | other => strictOne (fun _ => false) other
  | _, _ => .invalid

def expansion (q : Declared nb ni) : Option (Choice nb ni) := do
  let k ← scopeCode q
  let b ← q.body
  if ready q.roster = .known () then some (expand k b q.roster.expected) else none

theorem expansionExact (q : Declared nb ni) (v : Nat → Bool) (w : Nat → Int) (b : Choice nb ni)
    (h : expansion q = some b) : b.den v w = den q v w := by
  unfold expansion at h
  cases hc : scopeCode q with
  | none => simp [hc] at h
  | some k =>
    cases hb : q.body with
    | none => simp [hc,hb] at h
    | some body =>
      by_cases hr : ready q.roster = .known ()
      · have hm : expand k body q.roster.expected = b := by simpa [hc,hb,hr] using h
        obtain ⟨_,_,_,xs,hs,_,hp⟩ := readyExact q.roster hr
        rw [← hm,expandExact]
        simp only [den,hc,hb,hr,hs]
        exact (UIF.E67QuantifierPopulation.quantifierPerm k.op k.unit (codeComm k) (codeAssoc k)
          (fun a => body.den v (pushInt a w)) (populationPerm _ _ _ hp)).symm
      · simp [hc,hb,hr] at h

theorem knownRequiresReady (q : Declared nb ni) (v : Nat → Bool) (w : Nat → Int) (b : Bool)
    (h : den q v w = .known b) : ready q.roster = .known () := by
  unfold den at h
  cases hc : scopeCode q <;> cases hb : q.body <;> simp only [hc,hb] at h
  all_goals try contradiction
  cases hr : ready q.roster with
  | known u => cases u; rfl
  | invalid => simp [hr,strictOne] at h
  | withheld => simp [hr,strictOne] at h
  | unknown => simp [hr,strictOne] at h
  | absent => simp [hr,strictOne] at h
  | notApplicable => simp [hr,strictOne] at h

theorem knownOnEveryExpectedMember (q : Declared nb ni) (v : Nat → Bool) (w : Nat → Int)
    (b : Bool) (h : den q v w = .known b) :
    ∃ body, q.body = some body ∧
      ∀ a ∈ q.roster.expected, ∃ x, body.den v (pushInt a w) = .known x := by
  have hr := knownRequiresReady q v w b h
  obtain ⟨_,_,_,xs,hxs,_,hm⟩ := readyExact q.roster hr
  have hperm := populationPerm _ _ _ hm
  unfold den at h
  cases hc : scopeCode q with
  | none => simp [hc] at h
  | some k =>
    cases hb : q.body with
    | none => simp [hc,hb] at h
    | some body =>
      simp only [hc,hb,hr,hxs] at h
      have hknown := (UIF.E67FiniteQuantifiers.quantifiedKnownRequiresComplete k.op k.unit
        true (.known xs) (fun a => body.den v (pushInt a w)) b h).2
      obtain ⟨ys,hy,hn⟩ := hknown
      cases hy
      refine ⟨body,rfl,?_⟩
      intro a ha
      have ht := hn a (hperm.mem_iff.mpr ha)
      cases he : body.den v (pushInt a w) <;> simp_all [UIF.E67ScalarStatusCorrespondence.status]

theorem omissionBlocksAdmission (q : Declared nb ni) (xs : List Int) (x : Int)
    (hs : q.roster.submitted = .known xs) (he : x ∈ q.roster.expected) (hx : x ∉ xs) :
    ready q.roster ≠ .known () := by
  intro h
  obtain ⟨_,_,_,ys,hy,_,hm⟩ := readyExact q.roster h
  rw [hs] at hy
  cases hy
  exact hx ((populationPerm _ _ _ hm).mem_iff.mpr he)

def lower (q : Declared nb ni) (want : Bool) : Option Query :=
  (expansion q).map (fun a => ⟨nb,ni,[],a.lower want⟩)

theorem lowerExact (q : Declared nb ni) (want : Bool) (t : Query)
    (h : lower q want = some t) (v : Nat → Bool) (w : Nat → Int) :
    t.models v w ↔ den q v w = .known want := by
  unfold lower at h
  cases hb : expansion q with
  | none => simp [hb] at h
  | some a =>
    simp only [hb,Option.map_some,Option.some.injEq] at h
    subst t
    have hh := expansionExact q v w a hb
    rw [← hh,← choiceExact]
    simp [Query.models, Query.base, UIF.Phase0CheckedAffineSMT.Query.models,DNF]

-- A raw check is deliberately refused if the projected roster/body was not
-- admitted, rather than silently emitting an empty (unsatisfiable) query.
def verifyAgainst (q : Declared nb ni) (b : Bool) (e : Envelope) (raw : ByteArray) : Bool :=
  match lower q b with
  | none => false
  | some t => (t == e.query) && verifyParsed e raw

theorem verifiedQuantifier (q : Declared nb ni) (b : Bool) (e : Envelope) (raw : ByteArray)
    (h : verifyAgainst q b e raw = true) :
    (∃ t, lower q b = some t ∧ e.query = t) ∧
    match e.evidence with
    | .sat m => den q m.boolAt m.intAt = .known b
    | .unsat _ => ∀ v w, den q v w ≠ .known b := by
  unfold verifyAgainst at h
  cases hl : lower q b with
  | none => simp [hl] at h
  | some t =>
    have hh : t = e.query ∧ verifyParsed e raw = true := by simpa [hl,Bool.and_eq_true] using h
    have hv := (parsedEvidenceSound e raw hh.2).2.2.2
    refine ⟨⟨t,rfl,hh.1.symm⟩,?_⟩
    cases hs : e.evidence with
    | sat m =>
      rw [hs] at hv
      apply (lowerExact q b t hl m.boolAt m.intAt).mp
      rw [hh.1]
      exact hv.2.2
    | unsat ps =>
      rw [hs] at hv
      intro v w hden
      apply hv.2 v w
      rw [← hh.1]
      exact (lowerExact q b t hl v w).mpr hden

theorem omittedRosterCannotVerify (q : Declared nb ni) (xs : List Int) (x : Int)
    (hs : q.roster.submitted = .known xs) (he : x ∈ q.roster.expected) (hx : x ∉ xs)
    (b : Bool) (e : Envelope) (raw : ByteArray) :
    verifyAgainst q b e raw = false := by
  have hb := omissionBlocksAdmission q xs x hs he hx
  cases hc : scopeCode q <;> cases hs : q.body <;>
    simp [verifyAgainst,lower,expansion,hc,hs,hb]

#print axioms bindChoiceExact
#print axioms expandExact
#print axioms readyExact
#print axioms populationMatchesPinned
#print axioms expansionExact
#print axioms knownRequiresReady
#print axioms knownOnEveryExpectedMember
#print axioms omittedRosterCannotVerify
#print axioms lowerExact
#print axioms verifiedQuantifier

end UIF.Phase0CheckedFiniteQuantifier
