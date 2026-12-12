/- GENERATED from commit 21fd6de9467c75175910588e26101cc3ee13f55c, catalogue Git blob 5536de6da12f7cb0d86d8ce1dbf2e33ea11dd3e0, SHA-256 3c8144460b1c25ca09c83be0b297163541d54be4bb0c718f51184ea3ce70a41c. -/
import LogicalWarrant
import E67ScalarStatusCorrespondence
set_option warningAsError true
namespace UIF.SEM005ActualCatalogue
open UIF.ValueInference (Status Support qualifies)
open UIF.E67TypedScalar (Value strictOne)
open UIF.E67ScalarStatusCorrespondence (status)
def catalogueStatusNames : List String := ["known", "unknown", "absent", "withheld", "notApplicable", "invalid"]
def catalogueNotationNames : List String := ["true", "false", "unknown", "conflict"]
def encodeStatus : Status → String
  | .known => "known"
  | .unknown => "unknown"
  | .absent => "absent"
  | .withheld => "withheld"
  | .notApplicable => "notApplicable"
  | .invalid => "invalid"
def decodeStatus (s : String) : Option Status :=
  if s = "known" then some .known else
  if s = "unknown" then some .unknown else
  if s = "absent" then some .absent else
  if s = "withheld" then some .withheld else
  if s = "notApplicable" then some .notApplicable else
  if s = "invalid" then some .invalid else
  none
def encodeNotation (x : Support) : String :=
  match x with
  | ⟨true, false⟩ => "true"
  | ⟨false, true⟩ => "false"
  | ⟨false, false⟩ => "unknown"
  | ⟨true, true⟩ => "conflict"
def decodeNotation (s : String) : Option Support :=
  if s = "true" then some ⟨true, false⟩ else
  if s = "false" then some ⟨false, true⟩ else
  if s = "unknown" then some ⟨false, false⟩ else
  if s = "conflict" then some ⟨true, true⟩ else
  none
