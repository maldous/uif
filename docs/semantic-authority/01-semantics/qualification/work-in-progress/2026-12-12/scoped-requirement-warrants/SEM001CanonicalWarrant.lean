import SEM001CataloguePins
import E67ReferenceDenotation

set_option warningAsError true
/- SEM-001 candidate exact-identity warrant. Declared slice: ordinary
   envelope-bearing records, exact package imports, selected Term labels,
   independently fixed registry/root assignments and one settled view.
   Canonical roots represent stable declarations, not versioned definition
   text. This is not an authenticated archive, a migration acceptance rule
   or a qualification of special C02 envelope-exempt records. -/
namespace UIF.SEM001CanonicalWarrant
open UIF.E67ReferenceDenotation
open UIF.E67TemporalLineage (View Stamp Interval visible contains)
open UIF.E67TypedScalar (Value)
open UIF.SEM001CataloguePins (sourceCommit catalogueBlob profileDigest)

structure Allocation where
  root : Nat
  subject : Subject
  ownerLineage : Subject
  deriving DecidableEq

structure EnvelopeFields where
  namespaceId : Nat
  kind : Nat
  logical : Nat
  edition : Nat
  package : Exact
  schemaKind : Option Nat
  payloadFingerprint : Nat
  stamp : Stamp
  deriving DecidableEq

structure RevisionFields where
  namespaceId : Nat
  kind : Nat
  subjectId : Nat
  edition : Nat
  payloadFingerprint : Nat
  deriving DecidableEq

structure RecordRow where
  origin : Nat
  envelope : EnvelopeFields
  descriptor : RevisionFields
  declaredPackageNamespace : Nat
  -- Independent projection/navigation metadata; not an Envelope field.
  locator : String
  deriving DecidableEq

def envelopeKey (e : EnvelopeFields) : Exact :=
  ⟨⟨e.namespaceId,e.kind,e.logical⟩,e.edition⟩

def descriptorKey (r : RevisionFields) : Exact :=
  ⟨⟨r.namespaceId,r.kind,r.subjectId⟩,r.edition⟩

def recordKey (r : RecordRow) : Exact := envelopeKey r.envelope

def withoutLocator (r : RecordRow) : RecordRow := { r with locator := "" }

def asRevision (r : RecordRow) : Revision := ⟨recordKey r,r.envelope.stamp⟩

def coordinate (r : RecordRow) : Allocation :=
  ⟨r.origin,(recordKey r).subject,r.envelope.package.subject⟩

def joined (r : RecordRow) : Prop :=
  descriptorKey r.descriptor = recordKey r ∧
  r.descriptor.payloadFingerprint = r.envelope.payloadFingerprint ∧
  r.declaredPackageNamespace = r.envelope.namespaceId ∧
  r.envelope.schemaKind = some r.envelope.kind

theorem equalMappedKeyUnique {α κ : Type} (f : α → κ)
    (xs : List α) (h : (xs.map f).Nodup) {a b : α}
    (ha : a ∈ xs) (hb : b ∈ xs) (eq : f a = f b) : a = b := by
  induction xs with
  | nil => simp at ha
  | cons x xs ih =>
    obtain ⟨hx,ht⟩ := List.nodup_cons.mp h
    rcases List.mem_cons.mp ha with ea | ha <;> rcases List.mem_cons.mp hb with eb | hb
    · exact ea.trans eb.symm
    · subst a
      exact False.elim (hx (List.mem_map.mpr ⟨b,hb,eq.symm⟩))
    · subst b
      exact False.elim (hx (List.mem_map.mpr ⟨a,ha,eq⟩))
    · exact ih ht ha hb

structure ImportEdge where
  owner : Exact
  target : Exact
  deriving DecidableEq

inductive ImportReach (edges : List ImportEdge) (root : Exact) : Exact → Prop where
  | self : ImportReach edges root root
  | next {p q} : ImportReach edges root p → (⟨p,q⟩ : ImportEdge) ∈ edges →
      ImportReach edges root q

structure ResolutionScope where
  importer : Exact
  namespaceId : Nat
  kind : Nat
  baseline : Nat
  partition : Nat
  deriving DecidableEq

inductive Label where
  | canonical : Nat → Label
  | alias : String → Label
  deriving DecidableEq

structure TermRow where
  -- Exact decoded Term record key, not display text.
  revision : Exact
  termNamespace : Nat
  package : Exact
  name : Nat
  aliases : List String
  deriving DecidableEq

structure LabelEntry where
  label : Label
  subject : Subject
  deriving DecidableEq

def labels (t : TermRow) : List Label := .canonical t.name :: t.aliases.map Label.alias

def bindings (terms : List TermRow) : List LabelEntry :=
  terms.flatMap (fun t => (labels t).map (fun l => ⟨l,t.revision.subject⟩))

structure MembershipKey where
  baseline : Nat
  partition : Nat
  subject : Subject
  deriving DecidableEq

def membershipKey (m : Member) : MembershipKey :=
  ⟨m.baseline,m.partition,m.revision.identity.subject⟩

def activeAt (v : View) (m : Member) : Prop :=
  visible v m.revision.stamp ∧ contains m.validity v.validAt

instance (v : View) (m : Member) : Decidable (activeAt v m) := by
  unfold activeAt visible contains
  infer_instance

def activePopulation (v : View) (members : List Member) : List Member :=
  members.filter (fun m => decide (activeAt v m))

structure World where
  tree : String
  catalogue : String
  interpretationDigest : String
  scope : ResolutionScope
  view : View
  roots : List Allocation
  archive : List RecordRow
  imports : List ImportEdge
  importedExact : List Exact
  importRank : Exact → Nat
  terms : List TermRow
  members : List Member

structure Offering where
  records : List RecordRow
  terms : List TermRow
  members : List Member

-- All World populations are chosen independently of Offering and carry
-- external interpretation/source hypotheses, not verified signature flags.
def H (w : World) : Prop :=
  w.tree = sourceCommit ∧ w.catalogue = catalogueBlob ∧ w.interpretationDigest = profileDigest

def exactArchives (w : World) (o : Offering) : Prop :=
  (o.records.map withoutLocator).Perm (w.archive.map withoutLocator) ∧
  (w.archive.map recordKey).Nodup

def allocatedRecords (w : World) : Prop :=
  ∀ r, r ∈ w.archive → joined r ∧ coordinate r ∈ w.roots

def fixedRoots (w : World) : Prop :=
  (w.roots.map Allocation.root).Nodup ∧ (w.roots.map Allocation.subject).Nodup

def pinnedImportClosure (w : World) : Prop :=
  w.importedExact.Nodup ∧
  (∀ p, p ∈ w.importedExact ↔ ImportReach w.imports w.scope.importer p) ∧
  (∀ e, e ∈ w.imports → w.importRank e.target < w.importRank e.owner)

def validTerm (w : World) (t : TermRow) : Prop :=
  t.termNamespace = w.scope.namespaceId ∧ t.revision.subject.kind = w.scope.kind ∧
  t.package ∈ w.importedExact ∧
  ∃ r, r ∈ w.archive ∧ t.revision = recordKey r ∧
    t.package = r.envelope.package ∧ t.termNamespace = r.envelope.namespaceId ∧
    ∃ m, m ∈ w.members ∧ m.revision = asRevision r ∧
      m.baseline = w.scope.baseline ∧ m.partition = w.scope.partition ∧ activeAt w.view m

def fixedLabels (w : World) (o : Offering) : Prop :=
  o.terms.Perm w.terms ∧
  ((bindings w.terms).map LabelEntry.label).Nodup ∧
  (∀ t, t ∈ w.terms → validTerm w t)

def fixedMembers (w : World) (o : Offering) : Prop :=
  o.members.Perm w.members ∧
  ((activePopulation w.view w.members).map membershipKey).Nodup ∧
  (∀ m, m ∈ w.members → ∃ r, r ∈ w.archive ∧ m.revision = asRevision r)

-- Five formal criterion slots: physical carrier join, trusted root registry,
-- exact import/label interpretation, reproduction of the selected archive,
-- and exact independent membership in the declared view. No result flags.
structure D (w : World) (o : Offering) : Prop where
  physical : allocatedRecords w
  roots : fixedRoots w
  names : pinnedImportClosure w ∧ fixedLabels w o
  revisions : exactArchives w o
  membership : fixedMembers w o

def canonical (w : World) (o : Offering) (scope : ResolutionScope) (name : Label) :
    Option Subject :=
  if scope = w.scope ∧ o.terms.Perm w.terms then
    (sole ((bindings w.terms).filter (fun e => decide (e.label = name)))).map LabelEntry.subject
  else none

def sameAliasClass (w : World) (o : Offering) (scope : ResolutionScope) (a b : Label) : Prop :=
  ∃ s, canonical w o scope a = some s ∧ canonical w o scope b = some s

theorem canonicalOnlyPinned (w : World) (o : Offering) (scope : ResolutionScope) (l : Label)
    (s : Subject) (h : canonical w o scope l = some s) :
    scope = w.scope ∧ o.terms.Perm w.terms ∧
    ∃ t, t ∈ w.terms ∧ l ∈ labels t ∧ s = t.revision.subject := by
  by_cases hc : scope = w.scope ∧ o.terms.Perm w.terms
  · refine ⟨hc.1,hc.2,?_⟩
    unfold canonical at h
    simp only [hc,true_and,ite_true] at h
    cases hs : sole ((bindings w.terms).filter (fun e => decide (e.label = l))) with
    | none => simp [hs] at h
    | some e =>
      have he : e ∈ (bindings w.terms).filter (fun x => decide (x.label = l)) := by
        rw [(soleIff _ _).mp hs]
        simp
      have he' := List.mem_filter.mp he
      have hl : e.label = l := of_decide_eq_true he'.2
      have ht := List.mem_flatMap.mp he'.1
      obtain ⟨t,ht,hm⟩ := ht
      obtain ⟨k,hk,eq⟩ := List.mem_map.mp hm
      subst e
      simp [hs] at h
      change k = l at hl
      rw [hl] at hk
      exact ⟨t,ht,hk,h.symm⟩
  · simp [canonical,hc] at h

noncomputable def aliasReference (w : World) (o : Offering) (scope : ResolutionScope)
    (name : Label) : Value Exact :=
  match canonical w o scope name with
  | some s => logicalResult ⟨s,scope.baseline,scope.partition,w.view⟩ w.members o.members
  | none => .unknown

theorem aliasReferenceKeepsCanonical (w : World) (o : Offering) (scope : ResolutionScope)
    (a b : Label) (h : sameAliasClass w o scope a b) :
    aliasReference w o scope a = aliasReference w o scope b := by
  obtain ⟨x,ha,hb⟩ := h
  simp [aliasReference,ha,hb]

theorem resolvedThroughExactScope (w : World) (o : Offering) (q : ResolutionScope)
    (name : Label) (got : Exact) (h : aliasReference w o q name = .known got) :
    q = w.scope ∧ ∃ t m, t ∈ w.terms ∧ name ∈ labels t ∧
      m ∈ w.members ∧ m.baseline = q.baseline ∧ m.partition = q.partition ∧
      m.revision.identity = got ∧ got.subject = t.revision.subject ∧ activeAt w.view m := by
  classical
  cases e : canonical w o q name with
  | none => simp [aliasReference,e] at h
  | some s =>
    obtain ⟨hq,_,t,ht,hn,hs⟩ := canonicalOnlyPinned w o q name s e
    have h' : logicalResult ⟨s,q.baseline,q.partition,w.view⟩ w.members o.members = .known got :=
      by simpa [aliasReference,e] using h
    obtain ⟨_,m,_,hm,hmw,hr⟩ := logicalKnown _ _ _ _ h'
    exact ⟨hq,t,m,ht,hn,hmw,hr.1,hr.2.1,hm,hm ▸ hr.2.2.1.trans hs,hr.2.2.2⟩

structure Parent (w : World) (o : Offering) : Prop where
  recordHasStableExactIdentity :
    ∀ r, r ∈ o.records → joined r ∧ coordinate r ∈ w.roots
  canonicalRootStable :
    ∀ a b, a ∈ o.records → b ∈ o.records → a.origin = b.origin →
      (recordKey a).subject = (recordKey b).subject ∧
      a.envelope.package.subject = b.envelope.package.subject
  noTwoIndependentRoots :
    ∀ a b, a ∈ o.records → b ∈ o.records → (recordKey a).subject = (recordKey b).subject →
      a.origin = b.origin
  uniqueArchiveEdition :
    ∀ a b, a ∈ o.records → b ∈ o.records → recordKey a = recordKey b →
      withoutLocator a = withoutLocator b
  distinctEditionsDoNotCollapse :
    ∀ a b : RecordRow, a.envelope.edition ≠ b.envelope.edition → recordKey a ≠ recordKey b
  locatorDoesNotSubstitute :
    ∀ (a : RecordRow) (newLocator : String), recordKey { a with locator := newLocator } = recordKey a
  aliasChecked :
    ∀ q name s, canonical w o q name = some s →
      q = w.scope ∧ s.namespaceId = q.namespaceId ∧ s.kind = q.kind ∧
      ∃ t, t ∈ w.terms ∧ s = t.revision.subject ∧ name ∈ labels t ∧
        ImportReach w.imports q.importer t.package
  activeScopedMembershipUnique :
    ∀ a b, a ∈ w.members → b ∈ w.members → activeAt w.view a → activeAt w.view b →
      membershipKey a = membershipKey b → a.revision.identity = b.revision.identity
  aliasPreservesExactScopedMember :
    ∀ q name got, aliasReference w o q name = .known got →
      q = w.scope ∧ ∃ t m r, t ∈ w.terms ∧ name ∈ labels t ∧
        m ∈ w.members ∧ r ∈ w.archive ∧ m.baseline = q.baseline ∧
        m.partition = q.partition ∧ recordKey r = got ∧ got.subject = t.revision.subject ∧
        activeAt w.view m

theorem premisesEntailDeclaredParent (w : World) (o : Offering) (h : H w ∧ D w o) :
    Parent w o := by
  obtain ⟨_,d⟩ := h
  have fromArchive (r : RecordRow) (hr : r ∈ o.records) :
      ∃ a, a ∈ w.archive ∧ withoutLocator a = withoutLocator r :=
    List.mem_map.mp (d.revisions.1.mem_iff.mp (List.mem_map.mpr ⟨r,hr,rfl⟩))
  have fit (r : RecordRow) (hr : r ∈ o.records) : joined r ∧ coordinate r ∈ w.roots := by
    obtain ⟨a,ha,he⟩ := fromArchive r hr
    change joined (withoutLocator r) ∧ coordinate (withoutLocator r) ∈ w.roots
    rw [← he]
    exact d.physical a ha
  refine ⟨fit,?_,?_,?_,?_,?_,?_,?_,?_⟩
  · intro a b ha hb he
    have e := equalMappedKeyUnique Allocation.root w.roots d.roots.1
      (fit a ha).2 (fit b hb).2 he
    exact ⟨congrArg Allocation.subject e,congrArg Allocation.ownerLineage e⟩
  · intro a b ha hb he
    have e := equalMappedKeyUnique Allocation.subject w.roots d.roots.2
      (fit a ha).2 (fit b hb).2 he
    exact congrArg Allocation.root e
  · intro a b ha hb he
    obtain ⟨ra,hra,hpa⟩ := fromArchive a ha
    obtain ⟨rb,hrb,hpb⟩ := fromArchive b hb
    have k : recordKey ra = recordKey rb :=
      (congrArg recordKey hpa).trans (he.trans (congrArg recordKey hpb).symm)
    have hab := equalMappedKeyUnique recordKey w.archive d.revisions.2 hra hrb k
    exact hpa.symm.trans (hab ▸ hpb)
  · intro a b hEdition hKey
    exact hEdition (congrArg Exact.revision hKey)
  · intro _a _locator
    rfl
  · intro q name s he
    obtain ⟨hq,_,t,ht,hn,hs⟩ := canonicalOnlyPinned w o q name s he
    obtain ⟨hns,hk,hImport,r,_,hr,_,hrn,_⟩ := d.names.2.2.2 t ht
    have hScopeNamespace : t.revision.subject.namespaceId = w.scope.namespaceId :=
      congrArg (fun k : Exact => k.subject.namespaceId) hr |>.trans (hrn.symm.trans hns)
    subst q
    exact ⟨rfl,hs ▸ hScopeNamespace,hs ▸ hk,t,ht,hs,hn,(d.names.1.2.1 _).mp hImport⟩
  · intro a b ha hb hva hvb he
    have ha' : a ∈ activePopulation w.view w.members :=
      List.mem_filter.mpr ⟨ha,decide_eq_true hva⟩
    have hb' : b ∈ activePopulation w.view w.members :=
      List.mem_filter.mpr ⟨hb,decide_eq_true hvb⟩
    have eq := equalMappedKeyUnique membershipKey (activePopulation w.view w.members)
      d.membership.2.1 ha' hb' he
    exact congrArg (fun m : Member => m.revision.identity) eq
  · intro q l got he
    obtain ⟨hq,t,m,ht,hl,hm,hb,hp,hgot,hs,hv⟩ := resolvedThroughExactScope w o q l got he
    obtain ⟨r,hr,he'⟩ := d.membership.2.2 m hm
    exact ⟨hq,t,m,r,ht,hl,hm,hr,hb,hp,(congrArg Revision.identity he').symm.trans hgot,hs,hv⟩


theorem exactScopeLabelUnique (w : World) (o : Offering) (h : D w o)
    (a b : LabelEntry) (ha : a ∈ bindings w.terms) (hb : b ∈ bindings w.terms)
    (he : a.label = b.label) : a.subject = b.subject :=
  congrArg LabelEntry.subject
    (equalMappedKeyUnique _ _ h.names.2.2.1 ha hb he)

theorem reachableRanks (w : World) (h : pinnedImportClosure w)
    (q : Exact) (hr : ImportReach w.imports w.scope.importer q) :
    w.importRank q ≤ w.importRank w.scope.importer := by
  induction hr with
  | self => exact Nat.le_refl _
  | next _ edge ih => exact Nat.le_trans (Nat.le_of_lt (h.2.2 _ edge)) ih

theorem importsCannotReturnToImporter (w : World) (h : pinnedImportClosure w)
    (k : Exact) (hr : ImportReach w.imports w.scope.importer k)
    (back : (⟨k,w.scope.importer⟩ : ImportEdge) ∈ w.imports) : False :=
  Nat.not_lt_of_ge (reachableRanks w h k hr) (h.2.2 _ back)

theorem aliasResolvesDeclaringTermEdition (w : World) (o : Offering)
    (h : H w ∧ D w o) (q : ResolutionScope) (l : Label) (got : Exact)
    (he : aliasReference w o q l = .known got) :
    ∃ t, t ∈ w.terms ∧ l ∈ labels t ∧ t.revision = got := by
  obtain ⟨hq,t,m,ht,hl,hm,hb,hp,hgot,hs,hv⟩ := resolvedThroughExactScope w o q l got he
  obtain ⟨_,_,_,r,_,hrev,_,_,m',hm',hmrev,hb',hp',hv'⟩ := h.2.names.2.2.2 t ht
  have hm't : m'.revision.identity = t.revision :=
    (congrArg Revision.identity hmrev).trans hrev.symm
  subst q
  have keys : membershipKey m' = membershipKey m := by
    simp [membershipKey,hb',hp',hb,hp,hm't,hgot,hs]
  have eq := (premisesEntailDeclaredParent w o h).activeScopedMembershipUnique
    m' m hm' hm hv' hv keys
  exact ⟨t,ht,hl,hm't.symm.trans (eq.trans hgot)⟩


theorem identityTupleIff (a b : RecordRow) :
    recordKey a = recordKey b ↔
    a.envelope.namespaceId = b.envelope.namespaceId ∧
    a.envelope.kind = b.envelope.kind ∧ a.envelope.logical = b.envelope.logical ∧
    a.envelope.edition = b.envelope.edition := by
  simp only [recordKey,envelopeKey,Exact.mk.injEq,Subject.mk.injEq,and_assoc]

theorem singletonForExactLabel {α κ : Type} [DecidableEq κ]
    (key : α → κ) (xs : List α) (h : (xs.map key).Nodup) (b : α) (hb : b ∈ xs) :
    xs.filter (fun a => decide (key a = key b)) = [b] := by
  induction xs with
  | nil => simp at hb
  | cons a xs ih =>
    obtain ⟨hd,ht⟩ := List.nodup_cons.mp h
    rcases List.mem_cons.mp hb with e | hb
    · subst b
      have empty : xs.filter (fun x => decide (key x = key a)) = [] := by
        apply List.filter_eq_nil_iff.mpr
        intro x hx he
        exact hd (List.mem_map.mpr ⟨x,hx,of_decide_eq_true he⟩)
      simp [empty]
    · have ne : key a ≠ key b :=
        fun he => hd (List.mem_map.mpr ⟨b,hb,he.symm⟩)
      simp [ne,ih ht hb]

theorem declaredLabelsEntirelyNormalise (w : World) (o : Offering) (d : D w o)
    (t : TermRow) (ht : t ∈ w.terms) (l : Label) (hl : l ∈ labels t) :
    canonical w o w.scope l = some t.revision.subject := by
  let e : LabelEntry := ⟨l,t.revision.subject⟩
  have he : e ∈ bindings w.terms :=
    List.mem_flatMap.mpr ⟨t,ht,List.mem_map.mpr ⟨l,hl,rfl⟩⟩
  have hLabels :
      (bindings w.terms).filter (fun x => decide (x.label = l)) = [e] :=
    singletonForExactLabel LabelEntry.label _ d.names.2.2.1 e he
  have ready : w.scope = w.scope ∧ o.terms.Perm w.terms := ⟨rfl,d.names.2.1⟩
  simp only [canonical,ready,true_and,ite_true,hLabels,sole,Option.map_some]
  rfl

theorem sameCanonicalClassTrans (w : World) (o : Offering) (q : ResolutionScope) (a b c : Label)
    (ab : sameAliasClass w o q a b) (bc : sameAliasClass w o q b c) :
    sameAliasClass w o q a c := by
  obtain ⟨r,ha,hb⟩ := ab
  obtain ⟨s,hs,hc⟩ := bc
  have eq : r = s := Option.some.inj (hb.symm.trans hs)
  exact ⟨r,ha,eq.symm ▸ hc⟩

namespace Fixture

def exact (ns kind log rev : Nat) : Exact := ⟨⟨ns,kind,log⟩,rev⟩
def importer : Exact := exact 10 2 100 1
def packageFirst : Exact := exact 10 2 200 1
def packageSecond : Exact := exact 10 2 200 2

def row (root l r seq : Nat) (pkg : Exact) : RecordRow :=
  ⟨root,⟨10,1,l,r,pkg,some 1,99,⟨1,seq,4⟩⟩,⟨10,1,l,r,99⟩,10,"same-locator"⟩

def old : RecordRow := row 101 1 1 1 packageFirst
def current : RecordRow := row 101 1 2 2 packageSecond
def beta : RecordRow := row 102 2 1 3 packageSecond
def roots : List Allocation :=
  [⟨101,⟨10,1,1⟩,⟨10,2,200⟩⟩,⟨102,⟨10,1,2⟩,⟨10,2,200⟩⟩]
def alphaTerm : TermRow := ⟨exact 10 1 1 2,10,packageSecond,71,["alpha","aleph"]⟩
def betaTerm : TermRow := ⟨exact 10 1 2 1,10,packageSecond,72,["beta"]⟩

def scope : ResolutionScope := ⟨importer,10,1,7,1⟩
def view : View := ⟨1,3,5,2⟩
def mOld : Member := ⟨7,2,asRevision old,⟨0,10⟩⟩
def mCurrent : Member := ⟨7,1,asRevision current,⟨0,10⟩⟩
def mBeta : Member := ⟨7,1,asRevision beta,⟨0,10⟩⟩
def edge : ImportEdge := ⟨importer,packageSecond⟩
def world : World :=
  ⟨sourceCommit,catalogueBlob,profileDigest,scope,view,roots,[old,current,beta],
    [edge],[importer,packageSecond],(fun p => if p = importer then 1 else 0),
    [alphaTerm,betaTerm],[mOld,mCurrent,mBeta]⟩

-- A fixture offered with a different locator rather than rewriting its identity.
def offered : Offering :=
  ⟨[old,{ current with locator := "fresh-navigation-only" },beta],
   [alphaTerm,betaTerm],[mOld,mCurrent,mBeta]⟩

theorem fixtureImportClosure : pinnedImportClosure world := by
  refine ⟨by decide,?_,?_⟩
  · intro p
    constructor
    · intro hp
      have he : p = importer ∨ p = packageSecond := by
        simpa [world] using hp
      rcases he with he | he <;> subst p
      · exact .self
      · exact .next .self (by simp [world,scope,edge])
    · intro hp
      induction hp with
      | self => simp [world,scope]
      | next _ h _ih =>
        have he : _ = edge := List.mem_singleton.mp h
        have et := congrArg ImportEdge.target he
        exact List.mem_cons.mpr (Or.inr (List.mem_singleton.mpr et))
  · intro e he
    have eq := List.mem_singleton.mp he
    subst e
    decide

theorem fixturePhysical : allocatedRecords world := by
  intro r hr
  have hm : r = old ∨ r = current ∨ r = beta := by simpa [world] using hr
  rcases hm with h | h | h <;> subst r <;>
    unfold joined <;> decide

theorem alphaTermScoped : validTerm world alphaTerm := by
  refine ⟨rfl,rfl,by decide,current,by decide,rfl,rfl,rfl,?_,?_⟩
  · exact mCurrent
  · refine ⟨by decide,rfl,rfl,rfl,?_⟩
    decide

theorem betaTermScoped : validTerm world betaTerm := by
  refine ⟨rfl,rfl,by decide,beta,by decide,rfl,rfl,rfl,?_,?_⟩
  · exact mBeta
  · refine ⟨by decide,rfl,rfl,rfl,?_⟩
    decide

theorem fixtureMembers : fixedMembers world offered := by
  refine ⟨by decide,by decide,?_⟩
  intro m hm
  have e : m = mOld ∨ m = mCurrent ∨ m = mBeta := by simpa [world] using hm
  rcases e with e | e | e <;> subst m
  · exact ⟨old,by decide,rfl⟩
  · exact ⟨current,by decide,rfl⟩
  · exact ⟨beta,by decide,rfl⟩

theorem premisesInhabited : H world ∧ D world offered := by
  refine ⟨⟨rfl,rfl,rfl⟩,⟨fixturePhysical,?_,?_,?_,fixtureMembers⟩⟩
  · unfold fixedRoots
    decide
  · refine ⟨fixtureImportClosure,by decide,by decide,?_⟩
    intro t ht
    have e : t = alphaTerm ∨ t = betaTerm := by simpa [world] using ht
    rcases e with rfl | rfl
    · exact alphaTermScoped
    · exact betaTermScoped
  · unfold exactArchives
    decide

theorem fixtureAliasClass : sameAliasClass world offered scope (.alias "aleph") (.canonical 71) :=
  ⟨(recordKey current).subject,by decide,by decide⟩

theorem fixtureKnownEdition :
    aliasReference world offered scope (.alias "aleph") = .known (recordKey current) := by
  classical
  have hc : canonical world offered scope (.alias "aleph") = some (recordKey current).subject := by decide
  have hSel : selected ⟨(recordKey current).subject,scope.baseline,scope.partition,world.view⟩
      offered.members = [mCurrent] := by
    simp [selected,relevant,visible,contains,world,view,offered,scope,
      mOld,mCurrent,mBeta,asRevision,recordKey,envelopeKey,old,current,beta,row]
  rw [aliasReference,hc]
  change logicalResult ⟨(recordKey current).subject,scope.baseline,scope.partition,world.view⟩
    world.members offered.members = .known (recordKey current)
  have hPerm : offered.members.Perm world.members := by decide
  simp only [logicalResult,hPerm,ite_true,hSel,sole]
  rfl

theorem fixtureEditionsAndLocators :
    (recordKey old).subject = (recordKey current).subject ∧
    recordKey old ≠ recordKey current ∧ old.envelope.package ≠ current.envelope.package ∧
    current.locator = beta.locator ∧ current.envelope.payloadFingerprint = beta.envelope.payloadFingerprint ∧
    (recordKey current).subject ≠ (recordKey beta).subject := by decide

theorem otherPartitionCannotFallback :
    aliasReference world offered { scope with partition := 2 } (.alias "aleph") = .unknown := by
  have hc : canonical world offered { scope with partition := 2 } (.alias "aleph") = none := by decide
  simp [aliasReference,hc]

theorem wrongImportEditionDoesNotFallback :
    canonical world offered { scope with importer := exact 10 2 100 2 } (.alias "alpha") = none := by
  decide

theorem substitutedAliasDoesNotNormalise :
    canonical world { offered with terms := [{ alphaTerm with aliases := ["bad"] },betaTerm] }
      scope (.alias "bad") = none := by decide

theorem offeredConflictingOriginRejected : ¬ D world
    { offered with records := [{ old with origin := 102 },current,beta] } := by
  intro h
  have omission : ¬
    ([{ old with origin := 102 },current,beta].map withoutLocator).Perm
      (world.archive.map withoutLocator) := by decide
  exact omission h.revisions.1

end Fixture

theorem sameScopePremisesNonvacuous : ∃ w o, H w ∧ D w o :=
  ⟨Fixture.world,Fixture.offered,Fixture.premisesInhabited⟩

theorem sameScopeNoCounterexample :
    ¬ ∃ w o, (H w ∧ D w o) ∧ ¬ Parent w o := by
  rintro ⟨w,o,h,n⟩
  exact n (premisesEntailDeclaredParent w o h)

theorem scopedWarrantCandidate (w : World) (o : Offering) (premise : H w ∧ D w o) :
    w.catalogue = catalogueBlob ∧ w.interpretationDigest = profileDigest ∧ Parent w o :=
  ⟨premise.1.2.1,premise.1.2.2,premisesEntailDeclaredParent w o premise⟩

end UIF.SEM001CanonicalWarrant
