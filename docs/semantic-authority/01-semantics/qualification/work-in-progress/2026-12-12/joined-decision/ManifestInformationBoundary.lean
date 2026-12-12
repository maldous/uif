import ExactPopulationBijection

namespace UIF.ManifestInformationBoundary
open UIF.ExactJoinedManifest UIF.ExactPopulationBijection UIF.ProspectiveJoinedWorld

/-- Observation of the old, deliberately incomplete proof interface. This is
    not an authenticated manifest: it exposes names, sequence and token only. -/
structure LegacyObservation where
  frame : UIF.GOV001Greenfield.AttestationFrame
  selectedIds : List Nat
  selectedSequence : List Nat
  deriving DecidableEq

def oldInterface (w : W) : LegacyObservation :=
  ⟨assuranceFrame w, (visibleSchedule w).map (fun r => r.exactId),
   visibleInitialSchedule w⟩

theorem indistinguishableByOldInterface :
    oldInterface capWorld = oldInterface substituted := by decide

/-- A verifier that reads only the old interface cannot both validate the
    positive control and reject an actual changed population. -/
theorem oldInterfaceCannotBeAnExactVerifier (verify : LegacyObservation → Bool)
    (acceptGood : verify (oldInterface capWorld) = true) :
    verify (oldInterface substituted) = true := by
  simpa [indistinguishableByOldInterface] using acceptGood

theorem noLegacyVerifierSeparates :
    ¬ ∃ verify : LegacyObservation → Bool,
      verify (oldInterface capWorld) = true ∧ verify (oldInterface substituted) = false := by
  rintro ⟨verify, good, bad⟩
  rw [oldInterfaceCannotBeAnExactVerifier verify good] at bad
  cases bad

/-- Exposes the exact additional premise the old observer lost. A real
    implementation may carry a checked canonical commitment instead: it
    must show that the commitment actually binds these normalized values. -/
def exactInterface (w : W) : LegacyObservation × LeaseList :=
  (oldInterface w, visibleSchedule w)

theorem exactInterfaceSeparates : exactInterface capWorld ≠ exactInterface substituted := by
  intro same
  have p := congrArg Prod.snd same
  exact sameKeysAndFrameDoNotProveManifest.2.2.2.2 p.symm

#print axioms indistinguishableByOldInterface
#print axioms oldInterfaceCannotBeAnExactVerifier
#print axioms noLegacyVerifierSeparates
#print axioms exactInterfaceSeparates
end UIF.ManifestInformationBoundary
