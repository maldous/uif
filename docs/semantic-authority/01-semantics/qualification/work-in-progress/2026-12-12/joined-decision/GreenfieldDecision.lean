import ExactJoinedManifest

/- Exact RC4.2 prospective decision slice, pinned to 21fd6de9 / 5536de6d.
   Dispositions and the purpose-tagged derivation graph are derived outputs.
   The finite artifact representation checks exact recomputation and is not
   a claimed general cryptographic verifier or operational admission. -/
namespace UIF.GreenfieldDecision
open UIF
set_option maxRecDepth 4096
set_option maxHeartbeats 2000000

abbrev JWorld := GreenfieldCapacity.Prospective.World

inductive Decision where | accept | reject | defer
  deriving DecidableEq

inductive Sign where | positive | negative
  deriving DecidableEq

structure Origin where
  occurrence : Nat
  normative : Nat
  specification : Nat
  band : Nat
  subject : Nat
  candidate : Nat
  context : Nat
  partition : Nat
  journal : Nat
  recorded : Int
  validFrom : Int
  validUntil : Int
  deriving DecidableEq

structure EvidenceOffer where
  origin : Origin
  procedure : Nat
  trace : List Nat
  deriving DecidableEq

structure AssessmentResult where
  origin : Origin
  disposition : Sign
  deriving DecidableEq

-- Independent source: scope, exact revision keys, valid segment and procedures
-- are fixed prior to any evidence offer. A future source row is retained, not
-- silently ignored by selecting only successful or submitted observations.
def origin (o n s b : Nat) : Origin := ⟨o,n,s,b,101,8,87,10,45,1,2,8⟩
def authorityRoster : List Origin :=
  [origin 1101 5 811 6, origin 1102 5 812 7, origin 1103 5 813 8,
   origin 1104 5 814 9, origin 1105 5 815 10, origin 1106 5 816 11,
   origin 1107 701 820 12, origin 1108 701 820 14]

-- Order-preserving expansion: every band's derived rows fit below the next
-- original gate. The original joint view is the floor projection, not a
-- second candidate or a replacement of the accepted source view.
def rawCut (w : JWorld) : Nat := 16*w.frame.watermark+15
def assessmentPosition (o : Origin) : Nat := 16*o.band+6

theorem sameCutProjection (w : JWorld) :
    rawCut w / 16 = w.frame.watermark := by
  unfold rawCut
  omega

theorem expandedVisibility (w : JWorld) (o : Origin) :
    assessmentPosition o ≤ rawCut w ↔ o.band ≤ w.frame.watermark := by
  unfold assessmentPosition rawCut
  omega

def applicable (w : JWorld) (o : Origin) : Bool :=
  decide (o.subject = ProspectiveJoinedWorld.sharedId ∧
    o.candidate = w.frame.baseline ∧ o.context = ProspectiveJoinedWorld.contextId ∧
    o.partition = w.frame.partition ∧ o.validFrom ≤ w.frame.validAt ∧ w.frame.validAt < o.validUntil)

def visible (w : JWorld) (o : Origin) : Bool :=
  decide (o.journal = w.frame.journal ∧ assessmentPosition o ≤ rawCut w ∧
    o.recorded ≤ w.frame.knownAt)

def trustedPopulation (w : JWorld) : List Origin := authorityRoster.filter (visible w)

def expectedSpecKeys (w : JWorld) : List (Nat × Nat) :=
  (ProspectiveJoinedWorld.claimRoster w).requiredSpecs.flatMap
    (fun (k,specs) => specs.map (fun id => (k.normative,id)))

def closure (w : JWorld) (offers : List EvidenceOffer) : Bool :=
  decide (authorityRoster.map Origin.occurrence).Nodup &&
  decide (authorityRoster.map (fun o => (o.journal,assessmentPosition o))).Nodup &&
  GOV001Greenfield.exactlyOnce (expectedSpecKeys w)
    ((trustedPopulation w).map (fun o => (o.normative,o.specification))) &&
  GOV001Greenfield.exactlyOnce (trustedPopulation w) (offers.map EvidenceOffer.origin)

-- Two disjoint independently declared procedure-subject overlays, not a
-- mutable string alias for the normal evidence frame.
inductive Trial where | normal | overload
  deriving DecidableEq

def overlayToken : Trial → Nat | .normal => 9001 | .overload => 9002

-- Exact decoded forecast values, pinned independently of source and offer
-- supplied by a candidate. Both trial editions keep structural RC4.2 pins.
def scenarioLease (t : Trial) (l : GreenfieldCapacity.Prospective.Lease) :
    GreenfieldCapacity.Prospective.Lease :=
  if t = .overload ∧ l.exactId = 402 then {l with quantity := some ⟨20,true,4⟩} else l

def fixedForecast (t : Trial) : List GreenfieldCapacity.Prospective.Lease :=
  [⟨401,101,10,45,1,1,0,⟨2,.finite 5⟩,1,.issued,some ⟨10,true,1⟩⟩,
   scenarioLease t ⟨402,101,10,45,2,1,1,⟨4,.finite 6⟩,2,.issued,some ⟨20,true,3⟩⟩,
   ⟨403,101,10,45,3,1,1,⟨6,.finite 8⟩,3,.issued,some ⟨20,true,4⟩⟩,
   ⟨404,102,10,45,4,1,0,⟨2,.finite 4⟩,1,.issued,none⟩,
   ⟨405,102,10,45,5,1,1,⟨4,.finite 8⟩,2,.issued,none⟩]

def forecastPinned (t : Trial) (w : JWorld) : Bool :=
  decide (GreenfieldCapacity.Prospective.expected w = fixedForecast t)

def procedureId (o : Origin) : Nat := 2000 + o.specification

def encode (t : Trial) (o : Origin) (s : Sign) : List Nat :=
  [70199,overlayToken t,o.occurrence,o.normative,o.specification,16*o.band,o.subject,o.candidate,
    o.context,o.partition,o.journal,procedureId o,if s = .positive then 1 else 0]

def provedClauseSign (c : ProspectiveJoinedWorld.Clause)
    (_proof : ProspectiveJoinedWorld.clauseMeaning c) : Sign := .positive

def recompute (w : JWorld) (o : Origin) : Option Sign := do
  if !applicable w o then none
  else if o.normative = 5 then
    let c ← GOV001Greenfield.resolve ProspectiveJoinedWorld.specNo o.specification ProspectiveJoinedWorld.clauses
    return provedClauseSign c (ProspectiveJoinedWorld.provedClause c)
  else if o.normative = 701 ∧ o.specification = 820 then
    (ProspectiveJoinedWorld.allocationSign w).map (fun
      | .positive => .positive
      | .negative => .negative)
  else none

def verifyExactEvidence (t : Trial) (w : JWorld) (offer : EvidenceOffer) : Option AssessmentResult := do
  let p ← recompute w offer.origin
  if offer.procedure = procedureId offer.origin ∧ offer.trace = encode t offer.origin p
  then some ⟨offer.origin,p⟩ else none

def allAssessments (t : Trial) (w : JWorld) (offers : List EvidenceOffer) : Option (List AssessmentResult) :=
  if forecastPinned t w && closure w offers then offers.mapM (verifyExactEvidence t w) else none

inductive Tag where
  | decision | coverage | control | claim | warrant | criterionCoverage
  | assessment | applicability | evidence | verification | criterion
  | completeness | grant | seed | manifest | view | raw | procedure
  deriving DecidableEq, Ord

structure Node where
  tag : Tag
  id : Nat
  deriving DecidableEq, Ord

inductive Purpose where
  | population | evidence | integrity | applicability | assessment
  | warrant | authority | exclusion | derivation
  deriving DecidableEq, Ord

structure Edge where
  conclusion : Node
  premise : Node
  purpose : Purpose
  deriving DecidableEq, Ord

def rank (n : Node) : Nat :=
  match n.tag with
  | .seed | .manifest | .view | .raw | .procedure => 0
  | .grant => 1
  | .criterion => 2
  | .verification => 3
  | .evidence => 4
  | .applicability => 5
  | .assessment => 6
  | .completeness => 7
  | .criterionCoverage => 8
  | .warrant => if n.id = 73 then 10 else 9
  | .claim => 10
  | .control => 11
  | .coverage => 12
  | .decision => 13

def e (c : Tag) (i : Nat) (p : Tag) (j : Nat) (why : Purpose) : Edge := ⟨⟨c,i⟩,⟨p,j⟩,why⟩

def observationEdges (o : Origin) : List Edge :=
  let i := o.occurrence
  let c := o.specification
  let k := if o.normative = 5 then 61 else 62
  [e .criterion c .manifest 32 .population,
   e .verification i .raw i .integrity,
   e .verification i .procedure (procedureId o) .integrity,
   e .verification i .grant 35 .authority,
   e .verification i .view 9001 .derivation,
   e .evidence i .raw i .evidence,
   e .evidence i .procedure (procedureId o) .derivation,
   e .evidence i .verification i .integrity,
   e .applicability i .evidence i .evidence,
   e .applicability i .criterion c .applicability,
   e .applicability i .view 9001 .applicability,
   e .applicability i .grant 35 .authority,
   e .assessment i .criterion c .derivation,
   e .assessment i .evidence i .evidence,
   e .assessment i .applicability i .applicability,
   e .assessment i .verification i .integrity,
   e .assessment i .grant 35 .authority,
   e .completeness 9003 .raw i .population,
   e .completeness 9003 .assessment i .assessment,
   e .criterionCoverage c .assessment i .assessment,
   e .criterionCoverage c .criterion c .derivation,
   e .criterionCoverage c .completeness 9003 .population,
   e .claim k .criterionCoverage c .assessment]

def rootsGraph : List Edge :=
  [e .grant 35 .seed 35 .authority,e .grant 35 .manifest 32 .population,
   e .completeness 9003 .manifest 32 .population,
   e .completeness 9003 .view 9001 .derivation,
   e .completeness 9003 .grant 35 .authority,
   e .claim 61 .manifest 32 .population,e .claim 62 .manifest 32 .population,
   e .control 92 .manifest 32 .population,e .control 92 .claim 62 .derivation,
   e .coverage 100 .completeness 9003 .population,e .coverage 100 .manifest 32 .population,
   e .coverage 100 .claim 61 .derivation,e .coverage 100 .claim 62 .derivation,
   e .coverage 100 .control 92 .derivation,e .coverage 100 .grant 35 .authority,
   e .decision 1900 .coverage 100 .derivation,e .decision 1900 .seed 35 .authority,
   e .decision 1900 .grant 35 .authority,e .decision 1900 .manifest 32 .population,
   e .decision 1900 .view 9001 .derivation]

def warrantEdges (allPositive : Bool) (selected : List Origin) : List Edge :=
  let sem := selected.filter (fun o => decide (o.normative = 5))
  let cap := selected.filter (fun o => decide (o.normative = 701))
  let core := [e .warrant 71 .grant 35 .authority,e .warrant 71 .manifest 32 .derivation,
             e .claim 61 .warrant 71 .warrant] ++ sem.map (fun o => e .warrant 71 .raw o.occurrence .evidence)
  if allPositive then core ++
    [e .warrant 72 .grant 35 .authority,e .warrant 72 .manifest 32 .derivation,
     e .warrant 73 .grant 35 .authority,e .warrant 73 .warrant 72 .warrant,
     e .claim 62 .warrant 72 .warrant,e .control 92 .warrant 73 .warrant] ++
      cap.map (fun o => e .warrant 72 .raw o.occurrence .evidence)
  else core

def nodeAtOverlay (t : Trial) (n : Node) : Node :=
  if n.tag = .view then {n with id := overlayToken t} else n
def edgeAtOverlay (t : Trial) (ed : Edge) : Edge :=
  { ed with conclusion := nodeAtOverlay t ed.conclusion, premise := nodeAtOverlay t ed.premise }

def derivedDG (t : Trial) (w : JWorld) (allPositive : Bool) : List Edge :=
  let selected := trustedPopulation w
  (rootsGraph ++ selected.flatMap observationEdges ++ warrantEdges allPositive selected).map (edgeAtOverlay t)

def groundedLeaves (t : Trial) (w : JWorld) : List Node :=
  [⟨.seed,35⟩,⟨.manifest,32⟩,⟨.view,overlayToken t⟩] ++
  (trustedPopulation w).flatMap (fun o => [⟨.raw,o.occurrence⟩,⟨.procedure,procedureId o⟩])

def viewBound (t : Trial) (d : Edge) : Bool :=
  decide ((d.conclusion.tag = .view → d.conclusion.id = overlayToken t) ∧
    (d.premise.tag = .view → d.premise.id = overlayToken t))

def graphOK (t : Trial) (w : JWorld) (allPositive : Bool) (offer : List Edge) : Bool :=
  let derived := derivedDG t w allPositive
  decide (derived.length = offer.length) &&
  offer.all (viewBound t) &&
  (if derived = offer then true else GOV001Greenfield.exactlyOnce derived offer) &&
  (offer.all (fun e => decide (rank e.premise < rank e.conclusion))) &&
  (offer.all (fun e => decide (e.premise ∈ groundedLeaves t w ∨
       (offer.any (fun d => decide (d.conclusion = e.premise))) = true)))

inductive Path (es : List Edge) : Node → Node → Prop where
  | edge (d : Edge) : d ∈ es → Path es d.conclusion d.premise
  | trans {a b c} : Path es a b → Path es b c → Path es a c

theorem pathDecreases (es : List Edge)
    (r : (es.all (fun e => decide (rank e.premise < rank e.conclusion))) = true)
    {a b : Node} (p : Path es a b) : rank b < rank a := by
  induction p with
  | edge d h => exact of_decide_eq_true (List.all_eq_true.mp r d h)
  | trans _ _ x y => exact Nat.lt_trans y x

theorem noDecisionCycle (t : Trial) (w : JWorld) (allPositive : Bool) (es : List Edge)
    (h : graphOK t w allPositive es = true) (n : Node) : ¬ Path es n n := by
  have hh := (Bool.and_eq_true_iff.mp h).1
  intro p
  exact Nat.lt_irrefl _ (pathDecreases es (Bool.and_eq_true_iff.mp hh).2 p)

def authorityOK (w : JWorld) : Bool :=
  ProspectiveJoinedWorld.definitionBinding w &&
  decide (BootstrapTrust.seedMatches ProspectiveJoinedWorld.seed
    (ProspectiveJoinedWorld.bootstrap w) ProspectiveJoinedWorld.grant) &&
  ([5,701] : List Nat).all (fun n =>
    ([.assess,.warrant,.attest,.admit] : List BootstrapTrust.Action).all (fun a =>
      let q := ProspectiveJoinedWorld.req w n a
      decide (q.actor = ProspectiveJoinedWorld.grant.principal ∧
        q.scope = ProspectiveJoinedWorld.grant.scope ∧ q.action ∈ ProspectiveJoinedWorld.grant.actions ∧
        q.subject ∈ (ProspectiveJoinedWorld.bootstrap w).pin.population.subjects ∧
        BootstrapTrust.inWindow q.view.validAt ProspectiveJoinedWorld.grant.valid ∧
        BootstrapTrust.inWindow q.view.validAt q.subject.segment ∧
        BootstrapTrust.visible q.view ProspectiveJoinedWorld.materialised ∧
        BootstrapTrust.permit (ProspectiveJoinedWorld.authorityPolicies w) (ProspectiveJoinedWorld.policyOffer n a) q)))

def effectiveReceipts (w : JWorld) (results : List AssessmentResult) : List GOV001Greenfield.AssessmentReceipt :=
  results.map (fun a =>
    ⟨ProspectiveJoinedWorld.exactRef (a.origin.specification+1000),
     ProspectiveJoinedWorld.exactRef (a.origin.specification+100),
     ProspectiveJoinedWorld.assuranceKey w a.origin.normative,decide (a.disposition = .positive)⟩)

def coveragePass (w : JWorld) (rs : List AssessmentResult) : Bool :=
  let t := ProspectiveJoinedWorld.joinedTrusted w ProspectiveJoinedWorld.positiveOffer
  GOV001Greenfield.prospective {t with assessments := effectiveReceipts w rs} ProspectiveJoinedWorld.assuranceOffer

def decideFrom (t : Trial) (w : JWorld) (offers : List EvidenceOffer) (graph : List Edge) : Decision :=
  match allAssessments t w offers with
  | none => .defer
  | some effective =>
    let positive := effective.all (fun r => decide (r.disposition = .positive))
    if !(authorityOK w && graphOK t w positive graph) then .defer
    else if effective.any (fun r => decide (r.disposition = .negative)) then .reject
    else if coveragePass w effective then .accept else .defer

structure DerivedDecision where
  candidate : Nat
  profile : Nat
  context : Nat
  partition : Nat
  journal : Nat
  recordedThrough : Nat
  knownAt : Int
  validAt : Int
  overlay : Nat
  mode : BootstrapTrust.Mode
  prior : Option Nat
  assessor : Nat
  authority : Nat
  trustAnchor : Nat
  exactEffectiveAssessmentIds : List Nat
  disposition : Decision
  deriving DecidableEq

def canonicalAssessmentIds (w : JWorld) (rs : List AssessmentResult) : List Nat :=
  (trustedPopulation w).filterMap (fun o =>
    if rs.any (fun r => decide (r.origin = o))
    then some (o.specification+1000) else none)

def deriveDecision (t : Trial) (w : JWorld) (offers : List EvidenceOffer) (graph : List Edge) : DerivedDecision :=
  let rs := (allAssessments t w offers).getD []
  let ctx := ProspectiveJoinedWorld.bootstrap w
  ⟨w.frame.baseline,ctx.pin.population.profile,ProspectiveJoinedWorld.contextId,w.frame.partition,
    w.frame.journal,rawCut w,w.frame.knownAt,w.frame.validAt,overlayToken t,ctx.mode,ctx.prior,
    ProspectiveJoinedWorld.grant.principal,ProspectiveJoinedWorld.grant.identity,ctx.pin.trustAnchor,
    canonicalAssessmentIds w rs,decideFrom t w offers graph⟩

def offered (t : Trial) (o : Origin) (s : Sign) : EvidenceOffer := ⟨o,procedureId o,encode t o s⟩
-- Separate candidate materialisation order; no selection from result flags.
def positiveOffers : List EvidenceOffer :=
  [offered .normal (origin 1106 5 816 11) .positive,
   offered .normal (origin 1104 5 814 9) .positive,
   offered .normal (origin 1102 5 812 7) .positive,
   offered .normal (origin 1107 701 820 12) .positive,
   offered .normal (origin 1103 5 813 8) .positive,
   offered .normal (origin 1101 5 811 6) .positive,
   offered .normal (origin 1105 5 815 10) .positive]

def negativeOffers : List EvidenceOffer :=
  positiveOffers.map (fun f =>
    offered .overload f.origin (if f.origin.occurrence = 1107 then .negative else .positive))

def submittedDG (t : Trial) (os : List EvidenceOffer) (positive : Bool) : List Edge :=
  let supplied := os.map EvidenceOffer.origin
  let canon := authorityRoster.filter (fun o => decide (o ∈ supplied))
  (rootsGraph ++ canon.flatMap observationEdges ++ warrantEdges positive canon).map (edgeAtOverlay t)
def submissionGraph : List Edge := submittedDG .normal positiveOffers true
def failingGraph : List Edge := submittedDG .overload negativeOffers false

/-- No empty “success” count: 7 assessed items, two claims and one mapped
control in the imported GOV graph; raw view projects to the unchanged cut. -/
theorem normalForecastRefinesExactJoin (w : JWorld)
    (hp : forecastPinned .normal w = true)
    (hdef : ProspectiveJoinedWorld.definitionBinding w = true) :
    ExactJoinedManifest.exactDataBound ExactJoinedManifest.publishedPremise w := by
  refine ⟨hdef,rfl,?_⟩
  have h : GreenfieldCapacity.Prospective.expected w = fixedForecast .normal := of_decide_eq_true hp
  exact h.trans (by decide)

theorem positiveExactDecision :
    ExactJoinedManifest.boundJoined ExactJoinedManifest.publishedPremise ProspectiveJoinedWorld.capWorld ∧
    deriveDecision .normal ProspectiveJoinedWorld.capWorld positiveOffers submissionGraph =
      ⟨8,25,87,10,45,223,1,2,9001,.bootstrap,none,8,35,34,[1811,1812,1813,1814,1815,1816,1820],.accept⟩ :=
  ⟨ExactJoinedManifest.exactSourceIsInhabited,by decide⟩

theorem fullyObservedCapacityFailureRejects :
    deriveDecision .overload ProspectiveJoinedWorld.overload negativeOffers failingGraph =
      ⟨8,25,87,10,45,223,1,2,9002,.bootstrap,none,8,35,34,[1811,1812,1813,1814,1815,1816,1820],.reject⟩ := by decide

theorem graphNonvacuous :
    submissionGraph.length = 197 ∧
    graphOK .normal ProspectiveJoinedWorld.capWorld true submissionGraph = true := by decide

theorem omissionDefers :
    decideFrom .normal ProspectiveJoinedWorld.capWorld positiveOffers.tail submissionGraph = .defer := by decide

theorem alteredEvidenceDefers :
    let bad := positiveOffers.map (fun o => if o.origin.occurrence = 1107 then {o with trace := [1,2,3]} else o)
    decideFrom .normal ProspectiveJoinedWorld.capWorld bad submissionGraph = .defer := by decide

theorem omittedDerivationDefers :
    decideFrom .normal ProspectiveJoinedWorld.capWorld positiveOffers submissionGraph.tail = .defer := by decide

theorem circularDerivationDefers :
    decideFrom .normal ProspectiveJoinedWorld.capWorld positiveOffers
      (e .raw 1101 .decision 1900 .evidence :: submissionGraph) = .defer := by decide

theorem forgedPositiveCannotReverseOverload :
    decideFrom .overload ProspectiveJoinedWorld.overload positiveOffers failingGraph = .defer := by decide

theorem beyondCutInclusivityMutationDefers :
    decideFrom .normal ProspectiveJoinedWorld.capWorld
      (offered .normal (origin 1108 701 820 14) .positive :: positiveOffers) submissionGraph = .defer := by decide

def cheaperLease (l : GreenfieldCapacity.Prospective.Lease) :
    GreenfieldCapacity.Prospective.Lease :=
  if l.exactId = 402 then {l with quantity := some ⟨20,true,2⟩} else l

def matchingButSubstituted : JWorld :=
  { ProspectiveJoinedWorld.capWorld with
    sourceJournal := ProspectiveJoinedWorld.capWorld.sourceJournal.map cheaperLease
    submitted := ProspectiveJoinedWorld.capWorld.submitted.map cheaperLease }

theorem coChangedSourceAndOffersFailIndependentPin :
    ProspectiveJoinedWorld.allocationSign matchingButSubstituted = some .positive ∧
    forecastPinned .normal matchingButSubstituted = false ∧
    decideFrom .normal matchingButSubstituted positiveOffers submissionGraph = .defer := by decide

theorem exactOverloadIsNotNormalFrame :
    forecastPinned .overload ProspectiveJoinedWorld.overload = true ∧
    forecastPinned .normal ProspectiveJoinedWorld.overload = false ∧
    decideFrom .normal ProspectiveJoinedWorld.overload negativeOffers failingGraph = .defer := by decide

theorem wrongDerivationOverlayDefers :
    decideFrom .overload ProspectiveJoinedWorld.overload negativeOffers
      (submittedDG .normal negativeOffers false) = .defer := by decide

#print axioms sameCutProjection
#print axioms expandedVisibility
#print axioms pathDecreases
#print axioms noDecisionCycle
#print axioms normalForecastRefinesExactJoin
#print axioms positiveExactDecision
#print axioms fullyObservedCapacityFailureRejects
#print axioms graphNonvacuous
#print axioms omissionDefers
#print axioms alteredEvidenceDefers
#print axioms omittedDerivationDefers
#print axioms circularDerivationDefers
#print axioms forgedPositiveCannotReverseOverload
#print axioms beyondCutInclusivityMutationDefers
#print axioms coChangedSourceAndOffersFailIndependentPin
#print axioms exactOverloadIsNotNormalFrame
#print axioms wrongDerivationOverlayDefers

end UIF.GreenfieldDecision
