import Readback
namespace UIF.Spine
open Shared Dossier
structure Trial where
  prior : Parents.Prior
  held : AllCriteria.Source
  register : Qualification.Register
  packet : Qualification.Package
  file : Held
  offer : Offer
  model : Bundle.Model

def cut (a : Trial) := a.file.pin.cut
def subject (a : Trial) := bind a.file a.offer
def assembled (a : Trial) : Bundle.Model :=
  {a.model with
    assurance := Admission.overlay a.file.trust a.offer.packet
    temporal := ProofHistory.decisions a.file a.offer}

-- Inputs from the other five catalogue families. No assurance, exercise,
-- temporal verdict or bundle acceptance is supplied by this predicate.
structure Background (a : Trial) : Prop where
  held : a.file ∈ a.held.files
  sent : a.offer ∈ a.packet.entries.files
  same : a.offer.index = a.file.index
  common : Common.Valid (cut a) a.file.model
  ontology : Ontology.Valid (subject a) a.model.ontology
  evolution : Evolution.Valid (subject a) a.model.evolution
  evaluation : Evaluation.Valid (subject a) a.model.evaluation
  carriers : Carriers.Valid (subject a) a.model.carriers
  measures : Measures.Valid (subject a) a.model.measures
  base : a.model.ontology.snapshot = a.model.evolution.start
  grant : a.model.ontology.permit = a.model.evolution.permit
  delta : a.model.ontology.request = a.model.evolution.input.request

def accept (a : Trial) := Parents.check (cut a) a.prior a.held a.register a.packet

theorem checked (a : Trial) (b : Background a) (ok : accept a = true) :
    Exercise.exercise (subject a) a.file.trust a.offer.packet a.file.anchor = true :=
  ProofHistory.everyOffer _ _ _ _ (Parents.localCheck _ _ _ _ _ ok) a.file b.held a.offer b.sent b.same

theorem reconstitute (a : Trial) (b : Background a) (ok : accept a = true) :
    Bundle.Valid (subject a) (assembled a) := by
  have ex := checked a b ok
  obtain ⟨admit,other⟩ := Bool.and_eq_true_iff.mp ex
  obtain ⟨replay,aligned⟩ := of_decide_eq_true other
  obtain ⟨fixed,_⟩ := (Admission.exactGate ..).mp admit
  obtain ⟨_,_,_,_,_,_,_,_,_,objections,linked,_⟩ := fixed
  obtain ⟨left,sealed⟩ := Bool.and_eq_true_iff.mp admit
  have assurance := (Bool.and_eq_true_iff.mp left).2
  have temporal := Sealed.derive (subject a) a.file.trust.stamp a.file.trust.history
    a.file.anchor a.offer.packet.timeline (Bool.and_eq_true_iff.mpr ⟨decide_eq_true linked,sealed⟩)
  have facts : Records.facts (subject a) :=
    (Records.correspondence _).mp ⟨b.common,objections,replay,aligned⟩
  exact ⟨facts,b.ontology,b.evolution,assurance,temporal.1,b.evaluation,b.carriers,b.measures,
    b.base,b.grant,b.delta,(Bool.and_eq_true_iff.mp sealed).2⟩

def sample : Trial := ⟨Parents.prior,AllCriteria.demo,Qualification.register,Qualification.package,
  AllCriteria.first,AllCriteria.left,Bundle.demo⟩
theorem source : Background sample :=
  ⟨List.mem_cons_self, List.mem_cons_self, rfl,Objections.cleanValid,
   Bundle.live.ontology,Bundle.live.evolution,Bundle.live.evaluation,Bundle.live.carriers,
   Bundle.live.measures,Bundle.live.base,Bundle.live.grant,Bundle.live.delta⟩

theorem live : accept sample = true := Parents.live

theorem whole (a : Trial) (b : Background a) (ok : accept a = true) :
    (∀ k, Catalogue.duty (subject a) (assembled a) k) ∧
    (∀ p, Catalogue.parentCase (subject a) (assembled a) p) ∧
    Parents.Consequences (cut a) a.prior a.held a.register a.packet := by
  have h := reconstitute a b ok
  exact ⟨Catalogue.entailment _ _ h,Catalogue.consequence _ _ h,Parents.derive _ _ _ _ _ ok⟩

theorem nonempty :
    ∃ a, Background a ∧ accept a = true ∧ Bundle.Valid (subject a) (assembled a) :=
  ⟨sample,source,live,reconstitute _ source live⟩
end UIF.Spine
#print axioms UIF.Spine.checked
#print axioms UIF.Spine.reconstitute
#print axioms UIF.Spine.source
#print axioms UIF.Spine.live
#print axioms UIF.Spine.whole
#print axioms UIF.Spine.nonempty
