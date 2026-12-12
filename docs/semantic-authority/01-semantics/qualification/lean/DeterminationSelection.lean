import Std

/- C18/C24/C44/C50. Shared selection semantics for determination records.
   The trusted journal and authorised replacement facts are independent
   inputs. Exact identity fields are abstract semantic identifiers, not
   computational fingerprints or authenticity claims. -/
namespace UIF.DeterminationSelection

structure Key where
  subject : Nat
  criterion : Nat
  candidate : Nat
  context : Nat
  partition : Nat
  procedure : Nat
  trustPolicy : Nat
  deriving DecidableEq

inductive Verdict where
  | pass | fail | unknown
  deriving DecidableEq

structure Record where
  identity : Nat
  key : Key
  journal : Nat
  sequence : Nat
  recordedAt : Int
  assessedAt : Int
  start : Int
  finish : Int
  verdict : Verdict
  deriving DecidableEq

structure Frame where
  journal : Nat
  watermark : Nat
  knownAt : Int
  validAt : Int
  key : Key

structure Replacement where
  newer : Nat
  older : Nat
  boundary : Int
  deriving DecidableEq

def visible (f : Frame) (r : Record) : Prop :=
  r.journal = f.journal ∧ r.sequence ≤ f.watermark ∧ r.recordedAt ≤ f.knownAt

def relevant (f : Frame) (r : Record) : Prop :=
  visible f r ∧ r.key = f.key

def current (f : Frame) (r : Record) : Prop :=
  relevant f r ∧ r.assessedAt ≤ f.validAt ∧ r.start ≤ f.validAt ∧ f.validAt < r.finish

def journalOK (journal : List Record) : Prop :=
  (journal.map Record.identity).Nodup ∧
  ∀ a b, a ∈ journal → b ∈ journal →
    a.journal = b.journal → a.sequence = b.sequence → a = b

-- Exact independent overlay population, including historical/expired
-- records. The overlay must not be chosen from candidate assessments.
def overlayOK (f : Frame) (journal overlay : List Record) : Prop :=
  journalOK journal ∧ (overlay.map Record.identity).Nodup ∧
  ∀ r, r ∈ overlay ↔ r ∈ journal ∧ visible f r

def linkOK (authorised : Replacement → Prop) (l : Replacement)
    (newer older : Record) : Prop :=
  authorised l ∧ l.newer = newer.identity ∧ l.older = older.identity ∧
  newer.identity ≠ older.identity ∧ newer.key = older.key ∧
  older.assessedAt < newer.assessedAt ∧ newer.assessedAt ≤ l.boundary

def validLink (f : Frame) (overlay : List Record)
    (authorised : Replacement → Prop) (l : Replacement) : Prop :=
  ∃ n o, n ∈ overlay ∧ o ∈ overlay ∧ relevant f n ∧ relevant f o ∧
    linkOK authorised l n o

-- A submitted link relevant to the current key must resolve to its
-- exact visible endpoints and authorised boundary. Invalid/uncertain
-- links cannot be treated as an absent replacement.
def linksOK (f : Frame) (overlay : List Record)
    (authorised : Replacement → Prop) (links : List Replacement) : Prop :=
  ∀ l, l ∈ links → validLink f overlay authorised l

def suppressed (f : Frame) (overlay : List Record)
    (authorised : Replacement → Prop) (links : List Replacement)
    (r : Record) : Prop :=
  ∃ l n, l ∈ links ∧ n ∈ overlay ∧ relevant f n ∧
    linkOK authorised l n r ∧ l.boundary ≤ f.validAt

def effective (f : Frame) (overlay : List Record)
    (authorised : Replacement → Prop) (links : List Replacement)
    (r : Record) : Prop :=
  r ∈ overlay ∧ current f r ∧ ¬ suppressed f overlay authorised links r

-- Trusted independently enumerated relevant link population. Caller-
-- supplied exact facts are compared with the independently fixed list.
def completeSelection (f : Frame) (journal overlay : List Record)
    (authorised : Replacement → Prop) (trustedLinks submittedLinks : List Replacement) : Prop :=
  overlayOK f journal overlay ∧ trustedLinks.Nodup ∧ submittedLinks.Nodup ∧
  (∀ l, l ∈ trustedLinks ↔ l ∈ submittedLinks) ∧
  linksOK f overlay authorised submittedLinks

theorem overlayRejectsOmission (f : Frame) (j o : List Record) (r : Record)
    (hr : r ∈ j) (hv : visible f r) (missing : r ∉ o) :
    ¬ overlayOK f j o := fun h => missing ((h.2.2 r).mpr ⟨hr,hv⟩)

theorem overlayRejectsExtra (f : Frame) (j o : List Record) (r : Record)
    (hr : r ∈ o) (bad : ¬ visible f r) : ¬ overlayOK f j o :=
  fun h => bad ((h.2.2 r).mp hr).2

theorem sameTimeWatermarkExcludes (f : Frame) (r : Record)
    (h : f.watermark < r.sequence) : ¬ visible f r :=
  fun hv => Nat.not_lt_of_ge hv.2.1 h

theorem wrongJournalExcludes (f : Frame) (r : Record) (h : r.journal ≠ f.journal) :
    ¬ visible f r := fun hv => h hv.1

theorem linkSameKey (auth : Replacement → Prop) (l : Replacement) (n o : Record)
    (h : linkOK auth l n o) : n.key = o.key := h.2.2.2.2.1

theorem linkStrictlyLater (auth : Replacement → Prop) (l : Replacement) (n o : Record)
    (h : linkOK auth l n o) : o.assessedAt < n.assessedAt := h.2.2.2.2.2.1

theorem selfReplacementRejected (auth : Replacement → Prop) (l : Replacement) (r : Record) :
    ¬ linkOK auth l r r := fun h => h.2.2.2.1 rfl

theorem omittedTrustedLinkBlocks (f : Frame) (j o : List Record)
    (auth : Replacement → Prop) (trusted submitted : List Replacement) (l : Replacement)
    (hl : l ∈ trusted) (missing : l ∉ submitted) :
    ¬ completeSelection f j o auth trusted submitted :=
  fun h => missing ((h.2.2.2.1 l).mp hl)

theorem invalidLinkBlocks (f : Frame) (j o : List Record)
    (auth : Replacement → Prop) (trusted submitted : List Replacement) (l : Replacement)
    (hl : l ∈ submitted) (bad : ¬ validLink f o auth l) :
    ¬ completeSelection f j o auth trusted submitted :=
  fun h => bad (h.2.2.2.2 l hl)

theorem replacementNoResurrection (f : Frame) (o : List Record)
    (auth : Replacement → Prop) (links : List Replacement) (l : Replacement) (n old : Record)
    (hl : l ∈ links) (hn : n ∈ o) (hr : relevant f n)
    (hv : linkOK auth l n old) (hb : l.boundary ≤ f.validAt)
    (_expired : n.finish ≤ f.validAt) :
    ¬ effective f o auth links old :=
  fun h => h.2.2 ⟨l,n,hl,hn,hr,hv,hb⟩

def outcomePresent (f : Frame) (o : List Record) (auth : Replacement → Prop)
    (links : List Replacement) (v : Verdict) : Prop :=
  ∃ r, effective f o auth links r ∧ r.verdict = v

inductive Result where
  | incomplete | conflict | passed | failed
  deriving DecidableEq

noncomputable def determine (f : Frame) (j o : List Record)
    (auth : Replacement → Prop) (trusted links : List Replacement) : Result := by
  classical
  exact if ¬ completeSelection f j o auth trusted links then .incomplete
    else if outcomePresent f o auth links .pass ∧ outcomePresent f o auth links .fail then .conflict
    else if outcomePresent f o auth links .unknown then .incomplete
    else if outcomePresent f o auth links .pass then .passed
    else if outcomePresent f o auth links .fail then .failed
    else .incomplete

theorem incompleteNeverPasses (f : Frame) (j o : List Record)
    (auth : Replacement → Prop) (trusted links : List Replacement)
    (bad : ¬ completeSelection f j o auth trusted links) :
    determine f j o auth trusted links = .incomplete := by
  classical
  simp [determine,bad]

theorem conflictingEffectiveBlocks (f : Frame) (j o : List Record)
    (auth : Replacement → Prop) (trusted links : List Replacement)
    (hc : completeSelection f j o auth trusted links)
    (hp : outcomePresent f o auth links .pass) (hf : outcomePresent f o auth links .fail) :
    determine f j o auth trusted links = .conflict := by
  classical
  simp [determine,hc,hp,hf]

theorem passRequiresExactCompletePopulation (f : Frame) (j o : List Record)
    (auth : Replacement → Prop) (trusted links : List Replacement)
    (h : determine f j o auth trusted links = .passed) :
    completeSelection f j o auth trusted links ∧
    outcomePresent f o auth links .pass ∧ ¬ outcomePresent f o auth links .fail ∧
    ¬ outcomePresent f o auth links .unknown := by
  classical
  by_cases hc : completeSelection f j o auth trusted links
  · by_cases hp : outcomePresent f o auth links .pass
    · by_cases hf : outcomePresent f o auth links .fail
      · simp [determine,hc,hp,hf] at h
      · by_cases hu : outcomePresent f o auth links .unknown
        · simp [determine,hc,hp,hf,hu] at h
        · exact ⟨hc,hp,hf,hu⟩
    · by_cases hf : outcomePresent f o auth links .fail <;>
        by_cases hu : outcomePresent f o auth links .unknown <;>
        simp [determine,hc,hp,hf,hu] at h
  · simp [determine,hc] at h

theorem noEffectiveNeverPasses (f : Frame) (j o : List Record)
    (auth : Replacement → Prop) (trusted links : List Replacement)
    (none : ∀ r, ¬ effective f o auth links r) :
    determine f j o auth trusted links ≠ .passed := by
  intro h
  obtain ⟨_,⟨r,hr,_⟩,_,_⟩ := passRequiresExactCompletePopulation f j o auth trusted links h
  exact none r hr

-- Positive witness uses a complete one-record journal, not a candidate
-- supplied Boolean indicating that a claim has passed.
def exampleKey : Key := ⟨1,2,3,4,5,6,7⟩
def exampleFrame : Frame := ⟨1,1,2,2,exampleKey⟩
def exampleRecord : Record := ⟨1,exampleKey,1,1,1,1,0,3,.pass⟩

theorem completeWitness :
    completeSelection exampleFrame [exampleRecord] [exampleRecord] (fun _ => False) [] [] := by
  refine ⟨⟨⟨by simp,?_⟩,by simp,?_⟩,by simp,by simp,by simp,?_⟩
  · intro a b ha hb _ _
    have h1 : a = exampleRecord := List.mem_singleton.mp ha
    have h2 : b = exampleRecord := List.mem_singleton.mp hb
    exact h1.trans h2.symm
  · intro r
    constructor
    · intro hr
      have he : r = exampleRecord := List.mem_singleton.mp hr
      subst r
      exact ⟨by simp,by simp [visible,exampleFrame,exampleRecord]⟩
    · exact fun h => h.1
  · intro l hl
    simp at hl

theorem positiveEffectiveWitness :
    effective exampleFrame [exampleRecord] (fun _ => False) [] exampleRecord := by
  refine ⟨by simp,by simp [current,relevant,visible,exampleFrame,exampleRecord],?_⟩
  intro h
  obtain ⟨l,_n,hl,_⟩ := h
  simp at hl

theorem positiveDeterminationWitness :
    determine exampleFrame [exampleRecord] [exampleRecord] (fun _ => False) [] [] = .passed := by
  classical
  have hp : outcomePresent exampleFrame [exampleRecord] (fun _ => False) [] .pass :=
    ⟨exampleRecord,positiveEffectiveWitness,rfl⟩
  have hf : ¬ outcomePresent exampleFrame [exampleRecord] (fun _ => False) [] .fail := by
    intro h
    obtain ⟨r,hr,hv⟩ := h
    have he : r = exampleRecord := List.mem_singleton.mp hr.1
    subst r
    cases hv
  have hu : ¬ outcomePresent exampleFrame [exampleRecord] (fun _ => False) [] .unknown := by
    intro h
    obtain ⟨r,hr,hv⟩ := h
    have he : r = exampleRecord := List.mem_singleton.mp hr.1
    subst r
    cases hv
  simp [determine,completeWitness,hp,hf,hu]

#print axioms overlayRejectsOmission
#print axioms overlayRejectsExtra
#print axioms sameTimeWatermarkExcludes
#print axioms wrongJournalExcludes
#print axioms linkSameKey
#print axioms linkStrictlyLater
#print axioms selfReplacementRejected
#print axioms omittedTrustedLinkBlocks
#print axioms invalidLinkBlocks
#print axioms replacementNoResurrection
#print axioms incompleteNeverPasses
#print axioms conflictingEffectiveBlocks
#print axioms passRequiresExactCompletePopulation
#print axioms noEffectiveNeverPasses
#print axioms completeWitness
#print axioms positiveEffectiveWitness
#print axioms positiveDeterminationWitness
end UIF.DeterminationSelection
