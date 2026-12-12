import Phase0CheckedChoiceSMT
import Phase0CheckedAffineSources

/- Scope: exact lowering of a bounded known-Boolean/Integer C31 fragment to
   finite DNF. Arithmetic overflow is invalid, status reductions are strict,
   and a conditional visits only its selected branch. This is not raw record
   decoding and does not qualify the supplied lexical frame or declarations. -/
namespace UIF.Phase0CheckedChoiceSources
open UIF.Phase0CheckedChoiceSMT
open UIF.Phase0CheckedAffineSMT (Row dot dotScale rowChecks)
open UIF.Phase0CheckedAffineSources (KCondition IntegerDomain frame allRows bothRows
  knownConditionBridge conditionDomainExact targetCondition)
open UIF.E67TypedScalar (Value strictOne strictTwo select eval)

def DNF (v : Nat → Bool) (w : Nat → Int) (bs : List Branch) : Prop :=
  ∃ b ∈ bs, b.models v w

def join (a b : Branch) : Branch := ⟨a.guards++b.guards,a.rows++b.rows⟩
def product (as bs : List Branch) : List Branch := as.flatMap (fun a => bs.map (join a))

theorem joined (v : Nat → Bool) (w : Nat → Int) (a b : Branch) :
    (join a b).models v w ↔ a.models v w ∧ b.models v w := by
  simp only [join,Branch.models,List.mem_append]
  constructor
  · intro h
    exact ⟨⟨fun g hg => h.1 g (.inl hg),fun r hr => h.2 r (.inl hr)⟩,
           ⟨fun g hg => h.1 g (.inr hg),fun r hr => h.2 r (.inr hr)⟩⟩
  · rintro ⟨a,b⟩
    exact ⟨fun g h => h.elim (a.1 g) (b.1 g),fun r h => h.elim (a.2 r) (b.2 r)⟩

theorem union (v : Nat → Bool) (w : Nat → Int) (as bs : List Branch) :
    DNF v w (as++bs) ↔ DNF v w as ∨ DNF v w bs := by
  constructor
  · rintro ⟨b,hb,hm⟩
    exact (List.mem_append.mp hb).elim (fun h => .inl ⟨b,h,hm⟩) (fun h => .inr ⟨b,h,hm⟩)
  · intro h
    rcases h with ⟨b,hm,hb⟩ | ⟨b,hm,hb⟩
    · exact ⟨b,List.mem_append.mpr (.inl hm),hb⟩
    · exact ⟨b,List.mem_append.mpr (.inr hm),hb⟩

theorem productExact (v : Nat → Bool) (w : Nat → Int) (as bs : List Branch) :
    DNF v w (product as bs) ↔ DNF v w as ∧ DNF v w bs := by
  constructor
  · rintro ⟨x,hx,hm⟩
    obtain ⟨a,ha,hma⟩ := List.mem_flatMap.mp hx
    obtain ⟨b,hb,rfl⟩ := List.mem_map.mp hma
    have hj := (joined v w a b).mp hm
    exact ⟨⟨a,ha,hj.1⟩,⟨b,hb,hj.2⟩⟩
  · rintro ⟨⟨a,ha,ham⟩,⟨b,hb,hbm⟩⟩
    exact ⟨join a b,List.mem_flatMap.mpr ⟨a,ha,List.mem_map.mpr ⟨b,hb,rfl⟩⟩,
      (joined v w a b).mpr ⟨ham,hbm⟩⟩

def signedSlot (i : Nat) (b : Bool) : List Branch := [⟨[⟨i,b⟩],[]⟩]
theorem signedSlotExact (v : Nat → Bool) (w : Nat → Int) (i : Nat) (b : Bool) :
    DNF v w (signedSlot i b) ↔ v i = b := by
  simp [DNF,signedSlot,Branch.models,Guard.holds]

def violate (r : Row) : Row := ⟨r.coeffs.map (fun c => (-1)*c),-r.bound-1⟩
theorem violateExact (w : Nat → Int) (r : Row) : (violate r).holds w ↔ ¬ r.holds w := by
  simp only [violate,Row.holds,dotScale]
  omega

def leaf (p : KCondition n) (d : IntegerDomain) : Bool → List Branch
  | true => [⟨[],p.domainRows d ++ p.rows⟩]
  | false => p.rows.map (fun r => ⟨[],p.domainRows d ++ [violate r]⟩)

theorem violatedRow (w : Nat → Int) (rs : List Row) :
    (∃ r ∈ rs, (violate r).holds w) ↔ ¬ allRows w rs := by
  classical
  simp only [violateExact]
  constructor
  · rintro ⟨r,hr,hn⟩ h
    exact hn (h r hr)
  · intro h
    by_cases hf : ∃ r ∈ rs, ¬ r.holds w
    · exact hf
    · exfalso
      apply h
      intro r hr
      by_cases hm : r.holds w
      · exact hm
      · exact False.elim (hf ⟨r,hr,hm⟩)

def atomic (p : KCondition n) (d : IntegerDomain) (w : Nat → Int) : Value Bool :=
  if (p.domainRows d).all (Row.check w) then eval (frame n w) p.source else .invalid

theorem leafExact (v : Nat → Bool) (w : Nat → Int) (p : KCondition n) (d : IntegerDomain) (want : Bool) :
    DNF v w (leaf p d want) ↔ atomic p d w = .known want := by
  have ha : (p.domainRows d).all (Row.check w) = true ↔ allRows w (p.domainRows d) := by
    simp [List.all_eq_true,rowChecks,allRows]
  have hf : ¬ allRows w p.rows ↔ p.truth w = false := by
    rw [targetCondition n w p]
    cases p.truth w <;> simp
  cases want with
  | false =>
    have h : DNF v w (leaf p d false) ↔
        allRows w (p.domainRows d) ∧ ∃ r ∈ p.rows, (violate r).holds w := by
      constructor
      · rintro ⟨b,hb,hm⟩
        obtain ⟨r,hr,rfl⟩ := List.mem_map.mp hb
        have ht := (bothRows w (p.domainRows d) [violate r]).mp hm.2
        exact ⟨ht.1,r,hr,ht.2 _ (by simp)⟩
      · rintro ⟨hx,r,hr,hm⟩
        refine ⟨⟨[],p.domainRows d ++ [violate r]⟩, List.mem_map.mpr ⟨r,hr,rfl⟩,by simp,?_⟩
        apply (bothRows w (p.domainRows d) [violate r]).mpr
        exact ⟨hx,fun r' hr' => by simpa using (List.mem_singleton.mp hr').symm ▸ hm⟩
    rw [h,violatedRow,hf]
    by_cases hd : (p.domainRows d).all (Row.check w) = true
    · simp [atomic,hd,ha.mp hd,knownConditionBridge]
    · have hn := (not_congr ha).mp hd
      simp [atomic,hd,hn]
  | true =>
    have h : DNF v w (leaf p d true) ↔ allRows w (p.domainRows d) ∧ allRows w p.rows := by
      constructor
      · rintro ⟨b,hb,hm⟩
        rcases List.mem_singleton.mp hb with rfl
        exact (bothRows w _ _).mp hm.2
      · intro h
        exact ⟨⟨[],p.domainRows d ++ p.rows⟩,by simp [leaf],by simp,(bothRows w _ _).mpr h⟩
    rw [h,targetCondition n w p]
    by_cases hd : (p.domainRows d).all (Row.check w) = true
    · simp [atomic,hd,ha.mp hd,knownConditionBridge]
    · have hn := (not_congr ha).mp hd
      simp [atomic,hd,hn]

def truthPairs : List (Bool × Bool) := [(false,false),(false,true),(true,false),(true,true)]
def truthBranches (op : Bool → Bool → Bool) (a b : Bool → List Branch) (want : Bool) : List Branch :=
  truthPairs.flatMap (fun (x,y) => if op x y = want then product (a x) (b y) else [])

theorem truthBranchesExact (op : Bool → Bool → Bool) (a b : Bool → List Branch) (want : Bool)
    (v : Nat → Bool) (w : Nat → Int) :
    DNF v w (truthBranches op a b want) ↔
      ∃ x y, op x y = want ∧ DNF v w (a x) ∧ DNF v w (b y) := by
  constructor
  · rintro ⟨r,hr,hm⟩
    obtain ⟨⟨x,y⟩,_,he⟩ := List.mem_flatMap.mp hr
    by_cases hh : op x y = want
    · have hk : DNF v w (product (a x) (b y)) := ⟨r,by simpa [hh] using he,hm⟩
      exact ⟨x,y,hh,(productExact v w _ _).mp hk⟩
    · simp [hh] at he
  · rintro ⟨x,y,hh,hx,hy⟩
    obtain ⟨r,hr,hm⟩ := (productExact v w _ _).mpr ⟨hx,hy⟩
    have ht : (x,y) ∈ truthPairs := by cases x <;> cases y <;> simp [truthPairs]
    exact ⟨r,List.mem_flatMap.mpr ⟨(x,y),ht,by simpa [hh] using hr⟩,hm⟩

inductive Choice (nb ni : Nat) where
  | lit : Value Bool → Choice nb ni
  | slot : Fin nb → Choice nb ni
  | numeric : KCondition ni → IntegerDomain → Choice nb ni
  | neg : Choice nb ni → Choice nb ni
  | conj : Choice nb ni → Choice nb ni → Choice nb ni
  | disj : Choice nb ni → Choice nb ni → Choice nb ni
  | ite : Choice nb ni → Choice nb ni → Choice nb ni → Choice nb ni

def Choice.den (v : Nat → Bool) (w : Nat → Int) : Choice nb ni → Value Bool
  | .lit x => x
  | .slot i => .known (v i.val)
  | .numeric p d => atomic p d w
  | .neg a => strictOne (! ·) (a.den v w)
  | .conj a b => strictTwo (· && ·) (a.den v w) (b.den v w)
  | .disj a b => strictTwo (· || ·) (a.den v w) (b.den v w)
  | .ite c y n => select (c.den v w) (fun _ => y.den v w) (fun _ => n.den v w)

def Choice.lower : Choice nb ni → Bool → List Branch
  | .lit (.known a), b => if a=b then [⟨[],[]⟩] else []
  | .lit _, _ => []
  | .slot i, b => signedSlot i.val b
  | .numeric p d, b => leaf p d b
  | .neg a, b => a.lower (!b)
  | .conj a b, c => truthBranches (· && ·) a.lower b.lower c
  | .disj a b, c => truthBranches (· || ·) a.lower b.lower c
  | .ite c y n, b => product (c.lower true) (y.lower b) ++ product (c.lower false) (n.lower b)

theorem choiceExact (v : Nat → Bool) (w : Nat → Int) (e : Choice nb ni) (b : Bool) :
    DNF v w (e.lower b) ↔ e.den v w = .known b := by
  induction e generalizing b with
  | lit x =>
    cases x with
    | known g => cases g <;> cases b <;> simp [Choice.den,Choice.lower,Branch.models,DNF]
    | invalid | withheld | unknown | absent | notApplicable =>
      cases b <;> simp [Choice.den,Choice.lower,Branch.models,DNF]
  | slot i => simp [Choice.den,Choice.lower,signedSlotExact]
  | numeric p d => simp [Choice.den,Choice.lower,leafExact]
  | neg a ha =>
    rw [Choice.lower,Choice.den,ha]
    cases h : a.den v w with
    | known x => cases x <;> cases b <;> simp [strictOne]
    | invalid => cases b <;> simp [strictOne]
    | withheld => cases b <;> simp [strictOne]
    | unknown => cases b <;> simp [strictOne]
    | absent => cases b <;> simp [strictOne]
    | notApplicable => cases b <;> simp [strictOne]
  | conj a e ha he =>
    simp only [Choice.lower,Choice.den,truthBranchesExact,ha,he]
    rw [UIF.E67TypedScalar.strictKnownIff]
    exact ⟨fun ⟨x,y,h,hx,hy⟩ => ⟨x,y,hx,hy,h⟩,fun ⟨x,y,hx,hy,h⟩ => ⟨x,y,h,hx,hy⟩⟩
  | disj a e ha he =>
    simp only [Choice.lower,Choice.den,truthBranchesExact,ha,he]
    rw [UIF.E67TypedScalar.strictKnownIff]
    exact ⟨fun ⟨x,y,h,hx,hy⟩ => ⟨x,y,hx,hy,h⟩,fun ⟨x,y,hx,hy,h⟩ => ⟨x,y,h,hx,hy⟩⟩
  | ite c y n hc hy hn =>
    simp only [Choice.lower,Choice.den,union,productExact,hc,hy,hn]
    cases h : c.den v w with
    | known g => cases g <;> simp [select]
    | invalid => simp [select]
    | withheld => simp [select]
    | unknown => simp [select]
    | absent => simp [select]
    | notApplicable => simp [select]

def target (e : Choice nb ni) : Query := ⟨nb,ni,[],e.lower true⟩
theorem targetExact (e : Choice nb ni) (v : Nat → Bool) (w : Nat → Int) :
    (target e).models v w ↔ e.den v w = .known true := by
  rw [← choiceExact v w e true]
  simp [target,Query.models,Query.base,UIF.Phase0CheckedAffineSMT.Query.models,DNF]

theorem verifiedSourceChoice (e : Choice nb ni) (p : Evidence) (raw : ByteArray)
    (h : verifyParsed ⟨target e,p⟩ raw = true) :
    match p with
    | .sat m => e.den m.boolAt m.intAt = .known true
    | .unsat _ => ∀ v w, e.den v w ≠ .known true := by
  have hp := (parsedEvidenceSound ⟨target e,p⟩ raw h).2.2.2
  cases p with
  | sat m => exact (targetExact e m.boolAt m.intAt).mp hp.2.2
  | unsat ps => exact fun v w hm => hp.2 v w ((targetExact e v w).mpr hm)

#print axioms choiceExact
#print axioms targetExact
#print axioms verifiedSourceChoice

end UIF.Phase0CheckedChoiceSources
