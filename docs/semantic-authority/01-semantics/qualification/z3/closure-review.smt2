; Corrective restricted profile, composed with E35-E38 and three-state coverage.
; Exact independently selected issuance relation; grant data alone does not pin parent.
(declare-datatypes () ((IssuanceLink noIssuance (issuedLink (linkParent Int) (linkIssuer Actor)))))
(declare-const trustedIssuance (Array Int IssuanceLink))
(define-fun-rec strictAuth ((c AuthChain) (at Int) (wm Int) (known Int)) Bool
 (let ((d (adata c))) (and (= (select trustedGrants (gid d)) (presentGrant d)) (activeGrant d at wm known)
 (ite (is-rootA c) (and (= d pinnedRoot) (= (select trustedIssuance (gid d)) noIssuance))
 (let ((p (authParent c)) (pd (adata (authParent c))))
 (and (= (select trustedIssuance (gid d)) (issuedLink (gid pd) (issuedBy c)))
  (not (containsGrant p (gid d))) (not (= (grantee d) (grantee pd)))
  (= (issuedBy c) (grantee pd)) (delegable pd) (= (gpart d) (gpart pd))
  (>= (starts d) (starts pd)) (<= (ends d) (ends pd))
  (= (bvand (rights d) (rights pd)) (rights d))
  (< (gseq pd) (gseq d)) (<= (grecorded pd) (grecorded d))
  (strictAuth p at wm known) (activeGrant pd (issued d) (gseq d) (grecorded d))))))))
(define-fun strictCompetent ((w World) (c AuthChain) (actor Actor) (action (_ BitVec 2))) Bool
 (and (strictAuth c (validAt w) (watermark w) (knownAt w)) (= (grantee (adata c)) actor)
 (= (gpart (adata c)) (partition w)) (not (= action #b00))
 (= (bvand (rights (adata c)) action) action) (= (policy w) allow)))
; Actual finite submitted lists, not Boolean arrays alone (which erase duplicates).
(declare-const submittedKeys Keys)
(define-fun-rec keyMask ((ks Keys)) (Array AssuranceKey Bool)
 (ite (is-noKeys ks) ((as const (Array AssuranceKey Bool)) false)
 (store (keyMask (keyTail ks)) (keyHead ks) true)))
(define-fun-rec coveredKeys ((w World) (ks Keys)) Bool
 (ite (is-noKeys ks) true (and (covered3 w (keyHead ks)) (coveredKeys w (keyTail ks)))))
(define-fun coverage4 ((w World)) Bool
 (and (uniqueKeys trustedKeys) (uniqueKeys submittedKeys)
  (= (keyMask trustedKeys) (keyMask submittedKeys))
  (memberKey k0 trustedKeys) (= (select app3 k0) appTrue)
  (coveredKeys w trustedKeys)
  (= required (keyMask trustedKeys)) (= offered (keyMask submittedKeys))))
(define-fun admission4 ((w World) (c AuthChain) (actor Actor) (v Val)) Bool
 (and (accepted w) (strictCompetent w c actor #b10) (coverage4 w)
  (deepConforms intTy v) (is-intV v) (= (ival v) (score w))))
