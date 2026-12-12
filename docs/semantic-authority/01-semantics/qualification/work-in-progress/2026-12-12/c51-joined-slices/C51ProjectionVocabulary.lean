import DisclosureDenotation

namespace UIF.C51ProjectionVocabulary
open UIF.DisclosureDenotation (Facet)
def facets : List Facet := [.existence,.identity,.payload,.status,.cardinality,.provenance,.digest,.relationship,.derivedResult]
def facetCode : Facet → String
  | .existence => "existence"
  | .identity => "identity"
  | .payload => "payload"
  | .status => "status"
  | .cardinality => "cardinality"
  | .provenance => "provenance"
  | .digest => "digest"
  | .relationship => "relationship"
  | .derivedResult => "derivedResult"
def readFacet : String → Option Facet
  | "existence" => some .existence
  | "identity" => some .identity
  | "payload" => some .payload
  | "status" => some .status
  | "cardinality" => some .cardinality
  | "provenance" => some .provenance
  | "digest" => some .digest
  | "relationship" => some .relationship
  | "derivedResult" => some .derivedResult
  | _ => none
inductive Status where
  | known | unknown | absent | withheld | notApplicable | invalid
  deriving DecidableEq
def statusCode : Status → String
  | .known => "known"
  | .unknown => "unknown"
  | .absent => "absent"
  | .withheld => "withheld"
  | .notApplicable => "notApplicable"
  | .invalid => "invalid"
def statusFromToken (i : Int) : Option Status :=
  if i = 0 then some .known
  else if i = 1 then some .unknown
  else if i = 2 then some .absent
  else if i = 3 then some .withheld
  else if i = 4 then some .notApplicable
  else if i = 5 then some .invalid
  else none
end UIF.C51ProjectionVocabulary
