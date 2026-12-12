import FreshDetermination

namespace UIF.FreshDeterminationWitnesses
open UIF.FreshDetermination
open UIF.AuthorityOperators
open UIF.BootstrapTrust (Stamp View exampleKey exampleContext)
open UIF.BootstrapProspective (exampleFullSeed exampleFullGrant stepRequest)
open UIF.AuthorityOperatorWitnesses (actor sub cap ctx yesGuard facts)

def vkey : Key := ⟨.verification,exampleKey,77,91,88⟩
def akey : Key := {vkey with sort := .assessment}

def artifact : Observation := ⟨90,⟨30,1,1⟩,88,77,91,[13,17]⟩
def declaredProcedure : ProcedureBinding := ⟨77,91,88,[13,17]⟩

def oldV : Determination :=
  ⟨701,vkey,⟨30,2,1⟩,⟨30,1,1,1⟩,⟨1,6⟩,actor,90,none,[],none⟩
def oldA : Determination :=
  ⟨703,akey,⟨30,3,1⟩,⟨30,2,1,1⟩,⟨1,6⟩,actor,90,some 701,[],none⟩
def newV : Determination :=
  ⟨702,vkey,⟨30,4,2⟩,⟨30,3,2,2⟩,⟨2,4⟩,actor,90,none,[701],some 2⟩
def newA : Determination :=
  ⟨704,akey,⟨30,5,3⟩,⟨30,4,3,3⟩,⟨3,5⟩,actor,90,some 702,[703],some 3⟩

def verifyAction : Ref .action := ⟨211⟩
def assessAction : Ref .action := ⟨212⟩
def replaceVAction : Ref .action := ⟨213⟩
def replaceAAction : Ref .action := ⟨214⟩

def exactActionMap : List (Ref .action × BAction) :=
  [(verifyAction,.attest),(assessAction,.assess),(replaceVAction,.attest),(replaceAAction,.assess)]

def policyFor (action : Ref .action) (atSeq : Nat) : PolicyRow :=
  ⟨⟨atSeq+800⟩,⟨action,sub,actor,ctx⟩,21,3,⟨20,atSeq,1⟩,⟨0,6⟩,
   .contract yesGuard,.denyOverrides,0⟩

def clauseFor (p : PolicyRow) : RuleRow :=
  ⟨p.identity.revision+800,p.identity,⟨20,p.stamp.sequence+1,1⟩,⟨0,6⟩,
    .both (.capability cap) (.contract yesGuard),.permit,0⟩

def grantStamp : Stamp := ⟨20,7,1⟩

def pV := policyFor verifyAction 8
def pA := policyFor assessAction 10
def pRV := policyFor replaceVAction 12
def pRA := policyFor replaceAAction 14
def basePolicyRows : List PolicyRow := [pV,pA,pRV,pRA]
def laterDeny : RuleRow :=
  ⟨9000,pA.identity,⟨20,16,1⟩,⟨0,6⟩,.contract yesGuard,.deny,0⟩

def authorityFrameFor (r : Determination) : Frame :=
  ⟨33,21,3,ctx,r.before.validAt,1,⟨20,15,1,r.before.validAt⟩⟩

def makeLink (r : Determination) (purpose : Purpose) (p : PolicyRow) : Composition :=
  ⟨purpose,r.before,authorityFrameFor r,p.key,
   {stepRequest (allowedRole r) with view := (authorityFrameFor r).view},
   [p],[clauseFor p]⟩

def lv0 := makeLink oldV (.record vkey oldV.identity) pV
def la0 := makeLink oldA (.record akey oldA.identity) pA
def lv1 := makeLink newV (.record vkey newV.identity) pV
def la1 := makeLink newA (.record akey newA.identity) pA
def ev1 := makeLink newV (.replace vkey newV.identity oldV.identity 2) pRV
def ea1 := makeLink newA (.replace akey newA.identity oldA.identity 3) pRA

def environment : Env :=
  ⟨exampleContext,[exampleFullSeed],exampleFullGrant,grantStamp,[],exactActionMap,facts,
   basePolicyRows,basePolicyRows.map clauseFor ++ [laterDeny],30,[artifact],[declaredProcedure],
   [oldV,oldA,newV,newA],[lv0,la0,lv1,la1,ev1,ea1]⟩

def view0 : View := ⟨30,3,1,1⟩
def view1 : View := ⟨30,5,3,3⟩
def aEdge : Edge := ⟨newA,oldA.identity,some 3⟩
def vEdge : Edge := ⟨newV,oldV.identity,some 2⟩

theorem prospectiveJournalsValid :
    journalReady environment view0 = true ∧ journalReady environment view1 = true ∧
    let stamps := [grantStamp,
      UIF.AuthorityOperatorWitnesses.srow.stamp,
      UIF.AuthorityOperatorWitnesses.yesRow.stamp,UIF.AuthorityOperatorWitnesses.noRow.stamp,
      UIF.AuthorityOperatorWitnesses.unknownRow.stamp,UIF.AuthorityOperatorWitnesses.wrongTypeRow.stamp,
      UIF.AuthorityOperatorWitnesses.capRow.stamp] ++
      basePolicyRows.map PolicyRow.stamp ++ environment.ruleRows.map RuleRow.stamp
    (stamps.map Stamp.sequence).Nodup ∧ ∀ x, x ∈ stamps → x.journal = 20 := by
  decide

theorem nonvacuousTwoJournalAuthority :
    verifyRecord environment oldV = some true ∧
    verifyRecord environment newV = some true ∧
    assessRecord environment oldA = some true ∧
    assessRecord environment newA = some true ∧
    validEdge environment (verifyRecord environment) vEdge = true ∧
    validEdge environment (assessRecord environment) aEdge = true ∧
    assessmentPopulation environment view0 akey [] = some true ∧
    assessmentPopulation environment view1 akey [aEdge] = some true := by
  decide

theorem noNumericOrderAcrossJournals :
    newA.before.watermark < (authorityFrameFor newA).view.watermark ∧
    newA.recorded.sequence < grantStamp.sequence ∧
    (authorityFrameFor newA).view.knownAt < newA.before.knownAt ∧
    assessRecord environment newA = some true := by
  decide

theorem noJoinsDespitePolicyAndSeed :
    decideRequest environment.facts (authorityFrameFor newA)
        ⟨environment.policyRows,environment.ruleRows,la1.submittedPolicies,la1.submittedRules⟩ la1.query =
      .permit ∧
    assessRecord {environment with compositions := []} newA = none := by
  decide

theorem oneEdgeCannotBorrowRecordAuthority :
    let withoutEdge := {environment with compositions := [lv0,la0,lv1,la1,ev1]}
    assessRecord withoutEdge newA = some true ∧
    validEdge withoutEdge (assessRecord withoutEdge) aEdge = false ∧
    assessmentPopulation withoutEdge view1 akey [aEdge] = none := by
  decide

theorem verificationEdgeCannotBorrowAssessmentOrRecordPermit :
    let withoutEdge := {environment with compositions := [lv0,la0,lv1,la1,ea1]}
    verifyRecord withoutEdge newV = some true ∧
    verifyPopulation withoutEdge newA.before vkey = none ∧
    assessRecord withoutEdge newA = none := by
  decide

theorem wrongExactPairBlocks :
    let wrong := {la1 with evidencePrior := {la1.evidencePrior with knownAt := 2}}
    let env := {environment with compositions := [lv0,la0,lv1,wrong,ev1,ea1]}
    assessRecord env newA = none := by
  decide

theorem duplicateCompositionBlocks :
    assessRecord {environment with compositions := la1 :: environment.compositions} newA = none := by
  decide

theorem newEvidenceCutDoesNotSubstituteAuthorityCut :
    let laterFrame := {la1.authorityFrame with view := {la1.authorityFrame.view with watermark := 16}}
    let laterGrantRequest := {la1.grantRequest with view := laterFrame.view}
    let shifted := {la1 with authorityFrame := laterFrame, grantRequest := laterGrantRequest, submittedRules := la1.submittedRules ++ [laterDeny]}
    let newEnv := {environment with compositions := [lv0,la0,lv1,shifted,ev1,ea1]}
    assessRecord environment newA = some true ∧
    assessRecord newEnv newA = none := by
  decide

theorem expiredSupersedersDoNotReactivateEitherPredecessor :
    verifyPopulation environment ⟨30,5,3,4⟩ vkey = none ∧
    assessmentPopulation environment ⟨30,5,3,5⟩ akey [aEdge] = none := by
  decide

theorem authenticWrongOctetsDoNotVerify :
    let amended := {environment with observations := [{artifact with octets := [13,19]}]}
    verifyRecord amended oldV = some false ∧ assessRecord amended oldA = none := by
  decide

theorem cannotOmitDeclaredEdge :
    assessmentPopulation environment view1 akey [] = none := by
  decide

#print axioms prospectiveJournalsValid
#print axioms nonvacuousTwoJournalAuthority
#print axioms noNumericOrderAcrossJournals
#print axioms noJoinsDespitePolicyAndSeed
#print axioms oneEdgeCannotBorrowRecordAuthority
#print axioms verificationEdgeCannotBorrowAssessmentOrRecordPermit
#print axioms wrongExactPairBlocks
#print axioms duplicateCompositionBlocks
#print axioms newEvidenceCutDoesNotSubstituteAuthorityCut
#print axioms expiredSupersedersDoNotReactivateEitherPredecessor
#print axioms authenticWrongOctetsDoNotVerify
#print axioms cannotOmitDeclaredEdge
end UIF.FreshDeterminationWitnesses

