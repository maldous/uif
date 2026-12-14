import Refinement

namespace UIF.ViewHistory
open Shared Spine Dossier ApprovedViews

-- ExactRef is an opaque revision address. Its first component carries
-- the namespace identifier and makes no assertion of legal ownership.
def ref (k : Key) : ExactRef := ⟨k.ns,k.subject,k.rev⟩
def key (r : ExactRef) : Key := ⟨r.owner,r.logicalId,r.revision⟩

-- Read each independent, immutable prefix at its own position and cut.
-- Expiry and later supersession never delete a visible historical event.
def timeline (h : Held) : List Temporal.Entry :=
  (Sealed.visible h.pin.cut (ProofHistory.logbook h)).filter fun e =>
    decide (e.atKey = Temporal.domain h.pin.cut e.atKey.kind ∧ e.recorded ≤ h.pin.cut.known)

def entries (h : Held) := (timeline h).filter fun e => decide (e.atKey.kind = .assessment)
def rows (a : Trial) := a.held.files.flatMap entries

def start (e : Temporal.Entry) :=
  match e.replaces with
  | none => e.first
  | some (_,t) => max e.first t

structure Fact where
  address : Key
  begins : Nat
  positive : Bool
  deriving DecidableEq
structure Change where
  before : Key
  after : Key
  boundary : Nat
  deriving DecidableEq

def fact (e : Temporal.Entry) : Fact := ⟨e.id,start e,e.value⟩
def shift (e : Temporal.Entry) : Option Change :=
  e.replaces.map fun pair => ⟨pair.1,e.id,pair.2⟩

-- These entries report the recorded verdict. They do not assert that
-- every historical verdict remains the current assessment.
def render (v : Fact) : ReviewEntry :=
  ⟨ref v.address,v.begins,[],
    if v.positive then "Positive assessment" else "Negative assessment"⟩
def edge (v : Change) : Supersession :=
  ⟨ref v.before,ref v.after,v.boundary⟩

def assessments (a : Trial) : List ReviewEntry := ((rows a).map fact).map render
def supersessions (a : Trial) : List Supersession := ((rows a).filterMap shift).map edge

def read (e : ReviewEntry) : Fact :=
  ⟨key e.reference,e.effectiveAt.toNat,decide (e.statement = "Positive assessment")⟩
def readEdge (s : Supersession) : Change :=
  ⟨key s.prior,key s.replacement,s.effectiveAt.toNat⟩

theorem addressIff (a b : Key) : ref a = ref b ↔ a = b :=
  ⟨fun eq => congrArg key eq,fun eq => congrArg ref eq⟩

theorem recover (v : Fact) : read (render v) = v := by
  obtain ⟨k,t,b⟩ := v
  cases b <;> simp [read,render,key,ref]

theorem recoverEdge (v : Change) : readEdge (edge v) = v := by
  cases v
  simp [readEdge,edge,key,ref]

theorem lists (a : Trial) :
    (assessments a).map read = (rows a).map fact ∧
    (supersessions a).map readEdge = (rows a).filterMap shift := by
  constructor
  · unfold assessments
    rw [List.map_map]
    simp [Function.comp_def,recover]
  · unfold supersessions
    rw [List.map_map]
    simp [Function.comp_def,recoverEdge]

theorem reflection (a b : Trial) :
    (assessments a = assessments b ∧ supersessions a = supersessions b) ↔
      ((rows a).map fact = (rows b).map fact ∧
       (rows a).filterMap shift = (rows b).filterMap shift) := by
  constructor
  · rintro ⟨l,r⟩
    rw [← (lists a).1,← (lists b).1,← (lists a).2,← (lists b).2,l,r]
    exact ⟨rfl,rfl⟩
  · rintro ⟨l,r⟩
    unfold assessments supersessions
    rw [l,r]
    exact ⟨rfl,rfl⟩

theorem selected (h : Held) (e : Temporal.Entry) :
    e ∈ entries h ↔ Sealed.selected h.pin.cut (ProofHistory.logbook h) e ∧
      e.atKey.kind = .assessment := by
  simp [entries,timeline,Sealed.selected,Sealed.visibleIff]
  grind

theorem source (a : Trial) (r : ReviewEntry) :
    r ∈ assessments a ↔ ∃ h ∈ a.held.files, ∃ e,
      Sealed.selected h.pin.cut (ProofHistory.logbook h) e ∧
      e.atKey.kind = .assessment ∧ render (fact e) = r := by
  simp only [assessments,List.mem_map,rows,List.mem_flatMap,selected]
  grind

theorem allFiles (a : Trial) (ok : accept a = true) (h : Held) (mem : h ∈ a.held.files) :
    ∃ o ∈ a.packet.entries.files, o.index = h.index ∧ ProofHistory.passed h o ∧
      o.packet.timeline = timeline h := by
  have pass := Parents.localCheck _ _ _ _ _ ok
  obtain ⟨c,_,s,_,_,o,ho,scope,w⟩ := ProofHistory.matched _ _ _ _ pass h mem
  exact ⟨o,ho,scope.2.1,(Exercise.exact ..).mpr w,w.1.2.2.2.2.1.2.1⟩

theorem supersessionSource (a : Trial) (ok : accept a = true) (r : Supersession) :
    r ∈ supersessions a ↔ ∃ h ∈ a.held.files, ∃ old ∈ entries h, ∃ new ∈ entries h,
      ∃ t, new.replaces = some (old.id,t) ∧ old.atKey = new.atKey ∧
      old.assessed < new.assessed ∧ new.assessed ≤ t ∧
      edge ⟨old.id,new.id,t⟩ = r := by
  simp only [supersessions,List.mem_map,List.mem_filterMap,rows,List.mem_flatMap]
  constructor
  · rintro ⟨ch,⟨new,⟨h,mem,hit⟩,eq⟩,rfl⟩
    obtain ⟨o,_,_,yes,_⟩ := allFiles a ok h mem
    obtain ⟨ev,_⟩ := (Exercise.exact ..).mp yes
    obtain ⟨sel,kind⟩ := (selected ..).mp hit
    have legal := (ev.2.2.2.2.1.2.2 new sel).2
    cases e : new.replaces with
    | none => simp [shift,e] at eq
    | some pair =>
      obtain ⟨k,t⟩ := pair
      simp only [Sealed.priorOK,e] at legal
      obtain ⟨bound,old,inside,refId,same,prior⟩ := legal
      have prev : old ∈ entries h :=
        (selected ..).mpr ⟨inside,by rw [← same];exact kind⟩
      simp only [shift,e,Option.map_some,Option.some.injEq] at eq
      subst ch
      subst k
      exact ⟨h,mem,old,prev,new,hit,t,e,same.symm,prior,bound,rfl⟩
  · rintro ⟨h,mem,old,_,new,hit,t,e,_,_,_,rfl⟩
    exact ⟨_,⟨new,⟨h,mem,hit⟩,by simp [shift,e]⟩,rfl⟩
