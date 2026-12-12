; Three-state applicability and independently selected finite assurance keys.
(declare-datatypes () ((Applicability3 appTrue appFalse appUnknown)))
(declare-datatypes () ((ExclusionRecord noExclusion (exclusionRecord (exKey AssuranceKey) (exFalse Bool) (exVerified Bool) (exIndependent Bool) (exSeq Int) (exRecorded Int) (exStart Int) (exEnd Int)))))
(declare-datatypes ((Keys 0)) (((noKeys) (keyCons (keyHead AssuranceKey) (keyTail Keys)))))
(declare-const trustedKeys Keys)
(declare-const app3 (Array AssuranceKey Applicability3))
(declare-const exclusions3 (Array AssuranceKey ExclusionRecord))
(declare-const k1 AssuranceKey)
(define-fun-rec memberKey ((k AssuranceKey) (ks Keys)) Bool (ite (is-noKeys ks) false (or (= k (keyHead ks)) (memberKey k (keyTail ks)))))
(define-fun-rec uniqueKeys ((ks Keys)) Bool (ite (is-noKeys ks) true (and (not (memberKey (keyHead ks) (keyTail ks))) (uniqueKeys (keyTail ks)))))
(define-fun fitExclusion ((w World) (k AssuranceKey)) Bool
 (let ((e (select exclusions3 k))) (and (is-exclusionRecord e) (= (exKey e) k) (goodKey w k) (exFalse e) (exVerified e) (exIndependent e) (<= 1 (exSeq e)) (<= (exSeq e) (watermark w)) (<= (exRecorded e) (knownAt w)) (<= (exStart e) (validAt w)) (< (validAt w) (exEnd e)))))
(define-fun covered3 ((w World) (k AssuranceKey)) Bool
 (and (goodKey w k) (ite (= (select app3 k) appTrue) (and (derivedPass w k) (= (select exclusions3 k) noExclusion)) (and (= (select app3 k) appFalse) (fitExclusion w k)))))
(define-fun coverage3 ((w World)) Bool
 (and (uniqueKeys trustedKeys) (memberKey k0 trustedKeys) (= (select app3 k0) appTrue)
 (forall ((k AssuranceKey)) (and (= (select required k) (memberKey k trustedKeys)) (= (select offered k) (memberKey k trustedKeys)) (=> (memberKey k trustedKeys) (covered3 w k))))))
(define-fun admission3 ((w World) (c AuthChain) (actor Actor) (v Val)) Bool
 (and (accepted w) (competent w c actor #b10) (coverage3 w) (deepConforms intTy v) (is-intV v) (= (ival v) (score w))))
