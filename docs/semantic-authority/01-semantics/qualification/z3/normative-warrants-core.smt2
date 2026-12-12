; RC4.2 shared semantic refinement over E35--E38 and exact assurance/issuance closure.
; Explicit selected normative clauses. No claim of complete interpretation or external operational truth.
; All authority exercised below uses strictCompetent from closure-review.smt2.
(declare-datatypes () ((NSubject (ns (nsNamespace Int) (nsKind Int) (nsLogical Int)))))
(declare-datatypes () ((NRevision (nr (nrSubject NSubject) (nrEdition Int)))))
(declare-datatypes () ((NScoped (nk (nkPart Part) (nkSubject NSubject)))))
(declare-datatypes () ((NOption nMissing (nPresent (nRevision NRevision)))))
(declare-datatypes () ((NRecord nNoRecord (nRecord (nType Int) (nState Int) (nDimension Int) (nContent Int)
  (nRecorded Int) (nSeq Int) (nStart Int) (nEnd Int)))))
(declare-const archiveN (Array NRevision NRecord))
(declare-const selectionN (Array NScoped NOption))
(declare-const selectionAfterN (Array NScoped NOption))
(declare-const selectedBaselineN Int)
(define-fun nVisible ((w World) (r NRevision)) Bool
 (let ((p (select archiveN r))) (and (is-nRecord p) (<= 1 (nSeq p)) (<= (nSeq p) (watermark w))
  (<= (nRecorded p) (knownAt w)) (<= (nStart p) (validAt w)) (< (validAt w) (nEnd p)))))
(define-fun nResolve ((w World) (s (Array NScoped NOption)) (k NScoped)) NOption
 (let ((o (select s k))) (ite (and (= (nkPart k) (partition w)) (is-nPresent o)
   (= (nrSubject (nRevision o)) (nkSubject k)) (nVisible w (nRevision o))) o nMissing)))
; Exact references preserve immutable history independently of active selection.
(define-fun nHistorical ((r NRevision)) NRecord (select archiveN r))
(declare-const keyN NScoped)
(declare-const otherKeyN NScoped)
(declare-const revisionN NRevision)
(declare-const otherRevisionN NRevision)
; The actual selected history of E35 is an explicitly identified special case.
(define-fun e35Subject () NSubject (ns 0 0 0))
(define-fun e35Key ((w World)) NScoped (nk (partition w) e35Subject))
(define-fun e35Revision ((r Rev)) NRevision (nr e35Subject (ite (= r r1) 1 2)))
(define-fun bridgeN ((w World)) Bool
 (and (= (select selectionN (e35Key w)) (ite (= (selected w) none) nMissing (nPresent (e35Revision (selected w)))))
  (=> (not (= (selected w) none)) (and (= (nResolve w selectionN (e35Key w)) (nPresent (e35Revision (selected w))))
     (= (nContent (nHistorical (e35Revision (selected w)))) (score w))))))
; Definition, assertion and observation have disjoint constructors.
(declare-datatypes () ((NStatement (nDefinition (definedSubject NSubject) (definedMeaning Int))
 (nAssertion (assertedSubject NSubject) (assertedPredicate Int) (assertedContext Int))
 (nObservation (observedSubject NRevision) (measuredProperty Int) (observedContext Int) (observedActor Actor) (observedValue Int) (observedTime Int)))))
(declare-const statementN NStatement)
; Ordered n-ary tuple of exact typed role occurrences; no pairwise projection replaces it.
(declare-datatypes () ((NRole (role (roleId Int) (participant NRevision) (position Int) (participantType Int)))))
(declare-datatypes ((NRoles 0)) (((noRoles) (roleCons (firstRole NRole) (restRoles NRoles)))))
(declare-datatypes () ((NTuple (tuple (tupleId NRevision) (tupleBindings NRoles)))))
(declare-const tupleN NTuple)
(declare-const otherTupleN NTuple)
(declare-const roleTypesN (Array Int Int))
(define-fun-rec nRoleCount ((rs NRoles)) Int (ite (is-noRoles rs) 0 (+ 1 (nRoleCount (restRoles rs)))))
(define-fun-rec nRolesTyped ((rs NRoles)) Bool
 (ite (is-noRoles rs) true
  (let ((r (firstRole rs))) (and (is-nRecord (nHistorical (participant r))) (= (participantType r) (nType (nHistorical (participant r))))
   (= (participantType r) (select roleTypesN (roleId r))) (>= (position r) 0) (nRolesTyped (restRoles rs))))))
(define-fun-rec nHasPosition ((p Int) (rs NRoles)) Bool
 (ite (is-noRoles rs) false (or (= p (position (firstRole rs))) (nHasPosition p (restRoles rs)))))
(define-fun-rec nUniquePositions ((rs NRoles)) Bool
 (ite (is-noRoles rs) true (and (not (nHasPosition (position (firstRole rs)) (restRoles rs))) (nUniquePositions (restRoles rs)))))
(define-fun nTupleValid ((t NTuple)) Bool (and (>= (nRoleCount (tupleBindings t)) 2) (nRolesTyped (tupleBindings t)) (nUniquePositions (tupleBindings t))))
; Feature occurrences have their own count, not the length of a nested payload.
(declare-datatypes () ((NFeature (feature (featureRoot Int) (featureTy Ty) (featureMin Int) (featureMax Int) (featureRepresentation Int)))))
(declare-const featureN NFeature)
(declare-const occurrencesN Vals)
(define-fun-rec nLength ((xs Vals)) Int (ite (is-nilV xs) 0 (+ 1 (nLength (tailV xs)))))
(define-fun nFeatureOK ((f NFeature) (xs Vals)) Bool
 (and (<= 0 (featureMin f)) (<= (featureMin f) (featureMax f))
  (<= (featureMin f) (nLength xs)) (<= (nLength xs) (featureMax f)) (deepList (featureTy f) xs)))
; Exact version pins, term meaning, explicit migration with separately supplied verified proof.
(declare-datatypes () ((NPackage (package (pkgNamespace Int) (pkgEdition Int)))))
(declare-datatypes () ((NImport (importPin (importer NPackage) (imported NPackage) (importRank Int) (importedRank Int)))))
(declare-const importN NImport)
(declare-const trustedPackageRanksN (Array NPackage Int))
(declare-const oldPackageN NPackage)
(declare-const newPackageN NPackage)
(declare-const termN Int)
(declare-const packageMeaningN (Array NPackage (Array Int Int)))
(declare-datatypes () ((NMigration noMigration (migration (migFrom NPackage) (migTo NPackage) (migTerm Int) (migProof Int)))))
(declare-const migrationN NMigration)
(declare-const verifiedMigrationProofN (Array Int Bool))
(declare-const verifiedMigrationStatementN (Array Int NMigration))
(define-fun nImportOK ((i NImport)) Bool (and (distinct (importer i) (imported i)) (= (importRank i) (select trustedPackageRanksN (importer i))) (= (importedRank i) (select trustedPackageRanksN (imported i))) (< (importedRank i) (importRank i))))
(define-fun nMigrationOK ((o NPackage) (n NPackage) (term Int) (m NMigration)) Bool
 (or (= (select (select packageMeaningN o) term) (select (select packageMeaningN n) term))
  (and (is-migration m) (= (migFrom m) o) (= (migTo m) n) (= (migTerm m) term) (select verifiedMigrationProofN (migProof m)) (= (select verifiedMigrationStatementN (migProof m)) m))))
; A canonical compilation input is a finite map, not an input enumeration.
(declare-datatypes () ((NCompileInput (compileInput (compilePkg NPackage) (compileProfile Int) (compileTerms (Array Int Int))))))
(declare-const compileN NCompileInput)
(declare-const compileOtherN NCompileInput)
(define-fun nCompile ((i NCompileInput)) NCompileInput (compileInput (compilePkg i) (compileProfile i) (compileTerms i)))
; Four-valued support and monotone support accumulation, distinct from nonknown status.
(define-fun nQualifies ((x (_ BitVec 2))) Bool (= x #b01))
(define-fun nKnowledgeLE ((x (_ BitVec 2)) (y (_ BitVec 2))) Bool (= (bvand x y) x))
(declare-const supportN (_ BitVec 2))
(declare-const supportOtherN (_ BitVec 2))
(declare-const addSupportN (_ BitVec 2))
(declare-const sourceCompleteN Bool)
(declare-const bodyStratumN Int)
(declare-const headStratumN Int)
(define-fun nAbsenceAllowed () Bool (and sourceCompleteN (< bodyStratumN headStratumN)))
; Exact transformation and mutation relations over the same selection and immutable archive.
(declare-datatypes () ((NWriteKind createN replaceN retireN)))
(declare-datatypes () ((NWrite (write (writeKind NWriteKind) (writeTarget NScoped) (writeExpected NOption) (writeProposed NOption)))))
(declare-datatypes () ((NTransform (transform (transformId Int) (transformType Int) (transformSource Int) (transformTarget Int)
 (transformDimension Int) (transformAction (_ BitVec 2)) (transformEffect Int)))))
(declare-const writeN NWrite)
(declare-const transformN NTransform)
(declare-const declaredTransformsN (Array Int NTransform))
(declare-const operationTransformN Int)
(declare-const expectedBaselineN Int)
(declare-const protectedSelectionN (Array NScoped NOption))
(declare-const currentFenceN Int)
(declare-const presentedFenceN Int)
(define-fun nSameSubject ((o NOption) (k NScoped)) Bool
 (and (is-nPresent o) (= (nrSubject (nRevision o)) (nkSubject k))))
(define-fun nValidWrite ((w World) (x NWrite)) Bool
 (and (= (nkPart (writeTarget x)) (partition w)) (= (select selectionN (writeTarget x)) (writeExpected x))
  (ite (= (writeKind x) createN)
   (and (= (writeExpected x) nMissing) (nSameSubject (writeProposed x) (writeTarget x)) (nVisible w (nRevision (writeProposed x))))
   (ite (= (writeKind x) retireN)
    (and (nSameSubject (writeExpected x) (writeTarget x)) (= (writeProposed x) nMissing))
    (and (nSameSubject (writeExpected x) (writeTarget x)) (nSameSubject (writeProposed x) (writeTarget x))
      (distinct (writeExpected x) (writeProposed x)) (nVisible w (nRevision (writeProposed x))))))))
(define-fun nTransformOK ((t NTransform) (x NWrite)) Bool
 (and (= (select declaredTransformsN operationTransformN) t) (= (transformId t) operationTransformN)
  (= (transformAction t) #b10)
  (=> (is-nPresent (writeExpected x)) (let ((p (nHistorical (nRevision (writeExpected x)))))
    (and (is-nRecord p) (= (nType p) (transformType t)) (= (nState p) (transformSource t)) (= (nDimension p) (transformDimension t)))))
  (=> (is-nPresent (writeProposed x)) (let ((p (nHistorical (nRevision (writeProposed x)))))
    (and (is-nRecord p) (= (nType p) (transformType t)) (= (nState p) (transformTarget t)) (= (nContent p) (transformEffect t)) (= (nDimension p) (transformDimension t)))))))
(define-fun nCommit ((w World) (c AuthChain) (who Actor) (t NTransform) (x NWrite)) Bool
 (and (= expectedBaselineN selectedBaselineN) (= protectedSelectionN selectionN)
  (= currentFenceN presentedFenceN) (nValidWrite w x) (nTransformOK t x) (strictCompetent w c who #b10)))
(define-fun nAfter ((w World) (c AuthChain) (who Actor) (t NTransform) (x NWrite)) (Array NScoped NOption)
 (ite (nCommit w c who t x) (store selectionN (writeTarget x) (writeProposed x)) selectionN))
; Logical operation idempotency and receipts distinguish commitment from external effect.
(declare-datatypes () ((NOperationKey (opKey (opActor Actor) (opPartition Part) (opAction (_ BitVec 2)) (opIdentity Int)))))
(declare-datatypes () ((NEffect effectSucceeded effectFailed effectUnknown effectNotAttempted)))
(declare-datatypes () ((NCommitDisposition nCommitted nRejected nNotAttempted)))
(declare-datatypes () ((NReceipt (receipt (receiptOp NOperationKey) (receiptAttempt Int) (receiptCommit NCommitDisposition)
  (receiptBefore Int) (receiptAfter Int) (receiptDelta NWrite) (receiptEffect NEffect) (receiptIntegrity Int)))))
(declare-datatypes () ((NReplay nConflict nUnsettled (nPriorReceipt (priorReceipt NReceipt)))))
(declare-const opN NOperationKey)
(declare-const oldOpN NOperationKey)
(declare-const inputN Int)
(declare-const oldInputN Int)
(declare-const receiptN NReceipt)
(declare-const effectN NEffect)
(declare-const integrityVerifiedN (Array Int Bool))
(declare-const attemptN Int)
(declare-const newBaselineN Int)
(define-fun nReceiptOK ((w World) (c AuthChain) (who Actor) (t NTransform) (x NWrite) (r NReceipt)) Bool
 (and (= (receiptOp r) opN) (= (receiptAttempt r) attemptN) (> attemptN 0)
  (= (receiptBefore r) selectedBaselineN) (= (receiptEffect r) effectN) (= (receiptDelta r) x) (select integrityVerifiedN (receiptIntegrity r))
  (ite (nCommit w c who t x) (and (= (receiptCommit r) nCommitted) (= (receiptAfter r) newBaselineN) (distinct newBaselineN selectedBaselineN))
   (and (= (receiptCommit r) nRejected) (= (receiptAfter r) selectedBaselineN)))))
(define-fun nReplay ((o NOperationKey) (p NOperationKey) (i Int) (j Int) (r NReceipt)) NReplay
 (ite (or (distinct o p) (distinct i j)) nConflict
  (ite (or (distinct (receiptOp r) p) (not (select integrityVerifiedN (receiptIntegrity r))) (= (receiptEffect r) effectUnknown)) nUnsettled (nPriorReceipt r))))
(declare-const retryLimitN Int)
(declare-const acceptedRecoveryBaselineN Int)
(declare-const recoveryBaselineN Int)
(declare-const recoveryOperationN NOperationKey)
(define-fun nRetryOK ((r NReceipt)) Bool
 (and (> (receiptAttempt r) 0) (< (receiptAttempt r) retryLimitN) (not (= (receiptEffect r) effectUnknown))
  (= recoveryBaselineN acceptedRecoveryBaselineN) (= recoveryOperationN (receiptOp r))))
; Pinned artifacts and manifest dependencies, rank-decreasing mandatory dependency graph.
(declare-datatypes () ((NArtifact (artifact (artifactIdentity Int) (artifactEdition Int) (artifactContent Int)))))
(declare-datatypes ((NArtifacts 0)) (((noArtifacts) (artifactCons (firstArtifact NArtifact) (restArtifacts NArtifacts)))))
(declare-const artifactN NArtifact)
(declare-const otherArtifactN NArtifact)
(declare-const locatorN Int)
(declare-const locatorOtherN Int)
(declare-const artifactFingerprintN (Array NArtifact Int))
(declare-const artifactInputsN NArtifacts)
(declare-const entrypointN NArtifact)
(declare-const mandatoryInputsN NArtifacts)
(declare-const manifestBaselineN Int)
(declare-const manifestProfileN Int)
(declare-const expectedProfileN Int)
(define-fun-rec nMemberArtifact ((x NArtifact) (xs NArtifacts)) Bool
 (ite (is-noArtifacts xs) false (or (= x (firstArtifact xs)) (nMemberArtifact x (restArtifacts xs)))))
(define-fun-rec nSubsetArtifact ((xs NArtifacts) (ys NArtifacts)) Bool
 (ite (is-noArtifacts xs) true (and (nMemberArtifact (firstArtifact xs) ys) (nSubsetArtifact (restArtifacts xs) ys))))
(define-fun nManifestOK () Bool
 (and (= manifestBaselineN selectedBaselineN) (= manifestProfileN expectedProfileN)
  (nMemberArtifact entrypointN artifactInputsN) (nSubsetArtifact mandatoryInputsN artifactInputsN)))
; Independently fixed direct dependency lists. Exact closure is checked for every supplied owner.
(declare-const dependenciesN (Array NArtifact NArtifacts))
(declare-const artifactRankN (Array NArtifact Int))
(define-fun-rec nEdgesOK ((owner NArtifact) (ds NArtifacts) (all NArtifacts)) Bool
 (ite (is-noArtifacts ds) true (and (nMemberArtifact (firstArtifact ds) all)
  (< (select artifactRankN (firstArtifact ds)) (select artifactRankN owner))
  (nEdgesOK owner (restArtifacts ds) all))))
(define-fun-rec nClosedArtifacts ((xs NArtifacts) (all NArtifacts)) Bool
 (ite (is-noArtifacts xs) true (and (nEdgesOK (firstArtifact xs) (select dependenciesN (firstArtifact xs)) all)
  (nClosedArtifacts (restArtifacts xs) all))))
(define-fun nReconstructionOK () Bool (and nManifestOK (nClosedArtifacts artifactInputsN artifactInputsN)))
; Scope and data release are not implied by containment. Data class is explicit and approved independently.
(declare-datatypes () ((NDataClass syntheticData publicData productionData rawSecretData)))
(declare-const dataClassN NDataClass)
(declare-const approvedDataN (Array NDataClass Bool))
(declare-const scopeOverlapN Bool)
(define-fun nDataAllowed ((w World) (c AuthChain) (who Actor)) Bool
 (and (not (= dataClassN rawSecretData)) (select approvedDataN dataClassN) (strictCompetent w c who #b01)))
; Provider-neutral interface and actual adapter binding; observed preservation has a separate proof relation.
(declare-datatypes () ((NCapability (capability (capId Int) (capInput Ty) (capOutput Ty) (capCondition Int) (capProperty Int)))))
(declare-datatypes () ((NAdapter (adapter (adapterProvider Int) (adapterCap Int) (adapterIn Ty) (adapterOut Ty)
 (adapterCondition Int) (adapterProperty Int) (adapterProof Int)))))
(declare-const capabilityN NCapability)
(declare-const adapterN NAdapter)
(declare-const otherAdapterN NAdapter)
(declare-const verifiedCapabilityN (Array Int Bool))
(declare-const verifiedAdapterN (Array Int NAdapter))
(define-fun nAdapterOK ((c NCapability) (a NAdapter)) Bool
 (and (= (adapterCap a) (capId c)) (= (adapterIn a) (capInput c)) (= (adapterOut a) (capOutput c))
  (= (adapterCondition a) (capCondition c)) (= (adapterProperty a) (capProperty c))
  (select verifiedCapabilityN (adapterProof a)) (= (select verifiedAdapterN (adapterProof a)) a)))
; Resource quantities: selected single-unit two-lease profile over all symbolic instants.
(declare-datatypes () ((NLease (lease (leaseResource Int) (leaseQty Int) (leaseFrom Int) (leaseUntil Int) (leaseUnit Int)))))
(declare-const leaseN NLease)
(declare-const otherLeaseN NLease)
(declare-const capacityN Int)
(declare-const resourceN Int)
(declare-const resourceUnitN Int)
(declare-const leaseTimeN Int)
(define-fun nLeaseActive ((l NLease) (t Int)) Bool (and (<= (leaseFrom l) t) (< t (leaseUntil l))))
(define-fun nLeaseShape ((l NLease)) Bool (and (= (leaseResource l) resourceN) (= (leaseUnit l) resourceUnitN) (> (leaseQty l) 0) (< (leaseFrom l) (leaseUntil l))))
(define-fun nCapacityAt ((t Int)) Bool
 (and (nLeaseShape leaseN) (nLeaseShape otherLeaseN) (>= capacityN 0)
  (<= (+ (ite (nLeaseActive leaseN t) (leaseQty leaseN) 0) (ite (nLeaseActive otherLeaseN t) (leaseQty otherLeaseN) 0)) capacityN)))
; Exact obligation/control/criterion instances use one normative subject, origin, target, baseline and contextual segment.
(declare-datatypes () ((NObligation (obligation (oblOrigin NSubject) (oblTarget NRevision) (oblBaseline Int) (oblContext Int) (oblSpec Int)))))
(declare-datatypes () ((NControl (control (controlSubject NSubject) (controlRequirement NSubject) (controlSpec Int)))))
(declare-datatypes () ((NCriterion (criterionInstance (criterionOrigin NObligation) (criterionSpec Int) (criterionContext Int)))))
(declare-const obligationN NObligation)
(declare-const otherObligationN NObligation)
(declare-const controlN NControl)
(declare-const criterionN NCriterion)
(define-fun nCriterionOK ((c NCriterion) (o NObligation)) Bool
 (and (= (criterionOrigin c) o) (= (criterionSpec c) (oblSpec o)) (= (criterionContext c) (oblContext o))))
(define-fun nControlMaps ((c NControl) (o NObligation) (k NCriterion)) Bool
 (and (= (controlRequirement c) (oblOrigin o)) (= (controlSpec c) (oblSpec o)) (nCriterionOK k o)))
; Evidence occurrence, not just a content fingerprint or assertion; exact external verification remains an assumption.
(declare-datatypes () ((NEvidenceRecord (evidenceRecord (evidenceSubject NRevision) (evidenceCriterion NCriterion) (evidenceBaseline Int)
 (evidenceContext Int) (evidenceObserver Actor) (evidenceAuthor Actor) (evidenceObservedAt Int) (evidenceRecordedAt Int)
 (evidenceSequence Int) (evidenceFrom Int) (evidenceUntil Int) (evidenceArtifact NArtifact) (evidenceProof Int) (evidenceMeasured Int)))))
(declare-const evidenceN NEvidenceRecord)
(declare-const expectedObserverN Actor)
(declare-const evidenceVerifiedN (Array Int Bool))
(declare-const verifiedEvidenceStatementN (Array Int NEvidenceRecord))
(define-fun nEvidenceFits ((w World) (e NEvidenceRecord) (c NCriterion) (o NObligation)) Bool
 (and (nCriterionOK c o) (= (evidenceSubject e) (oblTarget o)) (= (evidenceCriterion e) c)
  (= (evidenceBaseline e) (oblBaseline o)) (= (evidenceBaseline e) selectedBaselineN)
  (= (evidenceContext e) (oblContext o)) (= (evidenceObserver e) expectedObserverN)
  (distinct (evidenceObserver e) (evidenceAuthor e)) (select evidenceVerifiedN (evidenceProof e)) (= (select verifiedEvidenceStatementN (evidenceProof e)) e)
  (<= 1 (evidenceSequence e)) (<= (evidenceSequence e) (watermark w)) (<= (evidenceRecordedAt e) (knownAt w))
  (<= (evidenceObservedAt e) (validAt w)) (<= (evidenceFrom e) (validAt w)) (< (validAt w) (evidenceUntil e))
  (nVisible w (evidenceSubject e))))
(define-fun nEvidencePass ((w World) (e NEvidenceRecord) (c NCriterion) (o NObligation)) Bool
 (and (nEvidenceFits w e c o) (= (evidenceMeasured e) (nContent (nHistorical (evidenceSubject e)))) (= (evidenceMeasured e) 1)))
; A scoped projection key retains target system/scope and source identity; edition is separately pinned.
(declare-datatypes () ((NProjectionKey (projectionKey (projectionSystem Int) (projectionPartition Part) (projectionSource NSubject)))))
(declare-datatypes () ((NProjection (projection (projectionIdentity NProjectionKey) (projectionRevision NRevision) (projectionExternal Int)))))
(declare-const projectionN NProjection)
(declare-const otherProjectionN NProjection)
(declare-const projectionAllocationN (Array Int NProjectionKey))
(define-fun nProjectionOK ((p NProjection)) Bool (and (= (projectionSource (projectionIdentity p)) (nrSubject (projectionRevision p))) (=> (distinct (projectionExternal p) 0) (= (select projectionAllocationN (projectionExternal p)) (projectionIdentity p)))))
; Exact exception applicability, independently verified authority and bounded validity.
(declare-datatypes () ((NException (exception (exceptionObligation NObligation) (exceptionAuthority AuthChain)
 (exceptionFrom Int) (exceptionUntil Int) (exceptionProof Int)))))
(declare-const exceptionN NException)
(declare-const exceptionVerifiedN (Array Int Bool))
(define-fun nExceptionOK ((w World) (x NException) (o NObligation) (who Actor)) Bool
 (and (= (exceptionObligation x) o) (<= (exceptionFrom x) (validAt w)) (< (validAt w) (exceptionUntil x))
  (select exceptionVerifiedN (exceptionProof x)) (strictCompetent w (exceptionAuthority x) who #b10)))
; Gap classification: absence of known observation is not established drift.
(declare-datatypes () ((NGap missingInformation drift missingCapability noGap)))
(declare-const observedKnownN Bool)
(declare-const capabilityKnownN Bool)
(declare-const capabilityPresentN Bool)
(declare-const measuredN Int)
(declare-const desiredN Int)
(define-fun nGap () NGap
 (ite (or (not observedKnownN) (not capabilityKnownN)) missingInformation
  (ite (not capabilityPresentN) missingCapability (ite (= measuredN desiredN) noGap drift))))
(define-fun nReplicaOK ((w World) (c AuthChain) (who Actor)) Bool
 (and nReconstructionOK (nAdapterOK capabilityN adapterN) (nDataAllowed w c who)))
; Integrated semantic bridge: exact common history, authority and coverage, criterion evidence,
; provider and reconstruction pins, not a candidate-provided pass bit.
(define-fun nIntegrated ((w World) (c AuthChain) (who Actor)) Bool
 (and (bridgeN w) (admission4 w c who (intV (score w))) (nReplicaOK w c who) (= (oblTarget obligationN) (e35Revision (selected w)))
  (nEvidencePass w evidenceN criterionN obligationN)))
