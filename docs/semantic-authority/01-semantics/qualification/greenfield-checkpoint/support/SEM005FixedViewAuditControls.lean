import SEM005FixedViewAudit

namespace UIF.SEM005FixedViewAuditControls
open UIF.SEM005FixedViewAudit
open UIF.SEM005CatalogueSlice (applyNode literalNode supportsCode qualifiesCode statusCode)
open UIF.E67TypedScalar (Value)
open UIF.E67ReferenceDenotation (Exact)
open UIF.LogicalWarrant (Polarity)
open UIF.ValueInference (Support)

def idAt (kind code : Nat) : Exact := ⟨⟨71,kind,code⟩,1⟩
def pDomain (i : Nat) : Exact := idAt 8 i
def pPins : DomainPins := ⟨pDomain 0,pDomain 1,pDomain 2,pDomain 3,pDomain 4,
  pDomain 5,pDomain 6,pDomain 7,1,2,3⟩
def l : Language := ⟨"synthetic-language","rc4.2","synthetic-contract-digest"⟩
def vk : ViewKey := ⟨idAt 3 20,idAt 2 30,10,20,7,4,"synthetic-overlay"⟩
def f : Frame := ⟨l,pPins,vk,10,20⟩
def k : PropositionKey := ⟨idAt 4 30,[⟨pDomain 60,0⟩],[]⟩
def p : PropositionRevision := ⟨idAt 1 40,k⟩
def pAlias : PropositionRevision := ⟨idAt 1 98,k⟩
def pos : AssertionRow :=
  ⟨idAt 5 50,p.identity,vk.context,⟨0,.finite 20⟩,⟨7,4,20⟩,.positive⟩
def neg : AssertionRow :=
  ⟨idAt 5 51,p.identity,vk.context,⟨0,.finite 20⟩,⟨7,3,20⟩,.negative⟩

def prepare (rows : List AssertionRow) : Selection :=
  ⟨vk,[p,pAlias],[p,pAlias],rows,rows,.known ()⟩
def literal (dom : Exact) (v : Literal) : SourceTree :=
  .node ⟨literalNode,none,dom,l,some ⟨dom,v⟩,[]⟩ []
def apply (op : String) (dom : Exact) (xs : List SourceTree) : SourceTree :=
  .node ⟨applyNode,some op,dom,l,none,[]⟩ xs
def ctx : SourceTree := literal pPins.context (.context (.known vk.context))
def bas : SourceTree := literal pPins.baseline (.baseline (.known vk.baseline))
def instant : SourceTree := literal pPins.instant (.instant (.known vk.validAt))
def keyArg : SourceTree := literal pPins.key (.key (.known k))
def aliasArg : SourceTree := literal pPins.propositionRef (.propositionRef (.known pAlias.identity))
def supportCall (a : SourceTree) : SourceTree :=
  apply supportsCode pPins.support [a,ctx,bas,instant]
def qualifiedCall (a : SourceTree) : SourceTree := apply qualifiesCode pPins.boolean [supportCall a]
def src : SourceTree := qualifiedCall keyArg
def qStatus (a : SourceTree) : SourceTree := apply statusCode pPins.status [a]

theorem matchingPositive : evalSource f (prepare [pos]) src = .known true := by decide
theorem exactPropositionAlias : evalSource f (prepare [pos]) (qualifiedCall aliasArg) = .known true := by decide
theorem completeZeroSupport :
    evalSupports f (prepare []) ⟨.known (.key k),.known vk.context,.known vk.baseline,.known vk.validAt⟩
      = .known ⟨false,false⟩ := by decide
theorem completeZeroBoolean : evalSource f (prepare []) src = .known false := by decide
theorem establishedNegativeOnly : evalSource f (prepare [neg]) src = .known false := by decide
theorem establishedConflict : evalSource f (prepare [pos,neg]) src = .known false := by decide
theorem incompletenessNonknown :
    evalSource f {prepare [pos] with completion := .unknown} src = .unknown := by decide
theorem omissionCannotLaunderConflict :
    evalSource f {prepare [pos,neg] with assertionRows := [pos]} src = .unknown := by decide
theorem evidenceWithheldNotUnknown :
    evalSource f {prepare [pos,neg] with completion := .withheld, assertionRows := [pos]} src = .withheld := by decide
theorem evidenceInvalidNotUnknown :
    evalSource f {prepare [pos] with completion := .invalid} src = .invalid := by decide
theorem absentReduces :
    evalSource f (prepare [pos]) (qualifiedCall (literal pPins.key (.key .absent))) = .unknown := by decide
theorem inapplicableReduces :
    evalSource f (prepare [pos]) (qualifiedCall (literal pPins.key (.key .notApplicable))) = .unknown := by decide
theorem operandInvalidDominatesWithheld :
    evalSource f (prepare [pos]) (apply qualifiesCode pPins.boolean
      [apply supportsCode pPins.support [literal pPins.key (.key .withheld), ctx, bas,
          literal pPins.instant (.instant .invalid)]]) = .invalid := by decide
theorem operandWithheldDominatesUnknown :
    evalSource f (prepare [pos]) (apply qualifiesCode pPins.boolean
      [apply supportsCode pPins.support [literal pPins.key (.key .withheld), ctx, bas,
          literal pPins.instant (.instant .unknown)]]) = .withheld := by decide
theorem knownReferenceKindRejects :
    evalSource f (prepare [pos])
      (qualifiedCall (literal pPins.propositionRef (.propositionRef (.known vk.context)))) = .invalid := by decide
theorem unresolvedReferenceBlocks :
    evalSource f (prepare [pos])
      (qualifiedCall (literal pPins.propositionRef (.propositionRef (.known (idAt 1 217))))) = .unknown := by decide
theorem unresolvedActiveRowBlocks :
    evalSource f (prepare [pos,{neg with proposition := idAt 1 99}]) src = .unknown := by decide
theorem duplicateOccurrenceBlocks : evalSource f (prepare [pos,pos]) src = .invalid := by decide
theorem contextNotMixed :
    evalSource f (prepare [pos,{neg with context := idAt 2 166}]) src = .known true := by decide
theorem sameTimestampHigherSequenceExcluded :
    evalSource f (prepare [pos,{neg with stamp := ⟨7,5,20⟩}]) src = .known true := by decide
theorem recordedAtAfterCutoffExcluded :
    evalSource f (prepare [pos,{neg with stamp := ⟨7,3,21⟩}]) src = .known true := by decide
theorem distinctJournalNotMixed :
    evalSource f (prepare [pos,{neg with stamp := ⟨8,3,20⟩}]) src = .known true := by decide
theorem halfOpenValidEndExcluded :
    evalSource f (prepare [pos,{neg with valid := ⟨0,.finite 10⟩}]) src = .known true := by decide
theorem substitutedViewInvalid :
    evalSource f {prepare [pos] with forView := {vk with overlayDigest := "substitute"}} src = .invalid := by decide
theorem wrongFrameRecordedThroughInvalid :
    evalSource {f with recordedThrough := vk.knownAt+1} (prepare [pos]) src = .invalid := by decide
theorem chronologyOperandCannotSelectOtherTime :
    evalSource f (prepare [pos]) (apply qualifiesCode pPins.boolean
      [apply supportsCode pPins.support [keyArg,ctx,bas,literal pPins.instant (.instant (.known 9))]])
      = .invalid := by decide
theorem resultDomainNotCoerced :
    evalSource f (prepare [pos]) (apply qualifiesCode pPins.support [supportCall keyArg]) = .invalid := by decide
theorem operandOrderNotCoerced :
    evalSource f (prepare [pos]) (apply qualifiesCode pPins.boolean
      [apply supportsCode pPins.support [keyArg,bas,ctx,instant]]) = .invalid := by decide
theorem knownRawPropositionMustUseCorrectDomain :
    evalSource f (prepare [pos]) (qualifiedCall (literal pPins.context (.key (.known k)))) = .invalid := by decide
theorem wrongOperatorNameRejected :
    evalSource f (prepare [pos]) (apply "qualify" pPins.boolean [supportCall keyArg]) = .invalid := by decide
theorem wrongArityRejected :
    evalSource f (prepare [pos]) (apply qualifiesCode pPins.boolean [supportCall keyArg,ctx]) = .invalid := by decide
theorem languageRevisionNeverAssumed :
    evalSource {f with language := {l with edition := "rc4.1"}} (prepare [pos]) src = .invalid := by decide
theorem unsupportedFieldCannotBeSilentlyErased :
    evalSource f (prepare [pos])
      (.node ⟨applyNode,some qualifiesCode,pPins.boolean,l,none,["countUnit"]⟩ [supportCall keyArg])
      = .invalid := by decide
theorem duplicateDomainPinsRejected :
    evalSource {f with pins := {pPins with context := pPins.baseline}} (prepare [pos]) src = .invalid := by decide
theorem statusKnownFalseNotUnknown :
    evalSourceStatus f (prepare []) (qStatus src) = .known .known := by decide
theorem statusReflectsUnknown :
    evalSourceStatus f {prepare [pos] with completion := .unknown} (qStatus src) = .known .unknown := by decide
theorem statusReflectsWithheld :
    evalSourceStatus f {prepare [pos] with completion := .withheld} (qStatus (supportCall keyArg)) = .known .withheld := by decide
theorem statusNotBoolean :
    evalSource f (prepare [pos]) (qStatus src) = .invalid := by decide

theorem literalValueDomainSeparate :
    evalSource f (prepare [pos]) (qualifiedCall
      (.node ⟨literalNode,none,pPins.key,l,some ⟨pPins.context,.key (.known k)⟩,[]⟩ []))
      = .invalid := by decide
theorem finiteIntervalInvalidCannotHideNegative :
    evalSource f (prepare [pos,{neg with valid := ⟨10,.finite 10⟩}]) src = .invalid := by decide
theorem explicitUnboundedEndPersists :
    evalSource f (prepare [pos,{neg with valid := ⟨0,.unbounded⟩}]) src = .known false := by decide

#print axioms matchingPositive
#print axioms completeZeroSupport
#print axioms omissionCannotLaunderConflict
#print axioms operandInvalidDominatesWithheld
#print axioms sameTimestampHigherSequenceExcluded
#print axioms statusReflectsUnknown
end UIF.SEM005FixedViewAuditControls
