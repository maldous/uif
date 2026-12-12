import SharedDenotation
import SharedCataloguePins
import AbstractFields
set_option warningAsError true
namespace UIF.SharedDenotation.Witnesses
open UIF.StrictComposition (Key Language Status)
open UIF.GreenArithmetic (Comparison)
open UIF.SharedCataloguePins (pinnedCodes pinnedStatuses catalogueSHA pinnedFixtureHalfEven pinnedFixtureExact pinnedFixturePorts)

def witnessOps : List Op :=
 [.arithmetic .add,.arithmetic .sub,.arithmetic .mul,.arithmetic .div,
  .comparison .eq,.comparison .neq,.comparison .lt,.comparison .le,.comparison .gt,.comparison .ge,
  .boolNot,.boolAnd,.boolOr,.supportNot,.supportAnd,.supportOr,.liftKnown,.qualifies,.status,.cond]
def witnessStatuses : List Status := [.known,.unknown,.absent,.withheld,.notApplicable,.invalid]
theorem actualOperatorRegisterCorrespondence :
    ["literal","variable"] ++ witnessOps.map code = pinnedCodes := by decide
theorem actualStatusRegisterCorrespondence :
    witnessStatuses.map statusCode = pinnedStatuses := by decide
#print axioms actualOperatorRegisterCorrespondence
#print axioms actualStatusRegisterCorrespondence

def lk (edition digest : String) : Language := ⟨"urn:greenfield:rc42:shared",edition,digest⟩
def lang := lk "numeric-support-fixed-half-even" pinnedFixtureHalfEven
def exactLang := lk "numeric-support-fixed-exact" pinnedFixtureExact
def exactKey (name : String) : Key := ⟨"urn:greenfield:rc42:shared","ValueDomain",name,"rev1"⟩
def I := exactKey "integer"
def D := exactKey "decimal"
def B := exactKey "Boolean"
def S := exactKey "LogicalSupport"
def E := exactKey "ValueStatus-enum"
def I₂ : Key := {I with revisionId:="r2"}
def route (o : Op) (ins : List Key) (out : Key) : Route := ⟨lang,o,ins,out⟩

def arithmeticRoutes :=
 [route (.arithmetic .add) [I,I] I,route (.arithmetic .sub) [I,I] I,
  route (.arithmetic .mul) [D,I] D,route (.arithmetic .div) [I,D] D]
def comparisonRoutes :=
 [.eq,.neq,.lt,.le,.gt,.ge].map (fun c => route (.comparison c) [D,D] B)
def boolSupportRoutes :=
 [route .boolNot [B] B,route .boolAnd [B,B] B,route .boolOr [B,B] B,
  route .supportNot [S] S,route .supportAnd [S,S] S,route .supportOr [S,S] S,
  route .liftKnown [B] S,route .qualifies [S] B,
  route .status [S] E,route .status [B] E,route .status [E] E,route .status [D] E,route .status [I] E,
  route .cond [B,B,B] B]
def prof : Profile :=
  ⟨lang,[(I,.integer),(D,.decimal),(B,.boolean),(S,.support),(E,.statusEnum),(I₂,.integer)],
    arithmeticRoutes ++ comparisonRoutes ++ boolSupportRoutes,.halfEven,100,-100,100⟩
def exactProf : Profile :=
  {prof with rounding := .exact, language := exactLang, routes := prof.routes.map (fun s => {s with language := exactLang})}
theorem fixtureDispatchedPortsMatchPinnedManifest :
    prof.routes.map (fun r => (code r.op,r.inputs.map Key.logicalId,r.output.logicalId))=pinnedFixturePorts := by decide
#print axioms fixtureDispatchedPortsMatchPinnedManifest
def fields : List Declaration := [⟨"n",I⟩,⟨"denominator",D⟩]
def frame (a b : Val) : Frame := ⟨lang,[⟨"n",a⟩,⟨"denominator",b⟩]⟩
def emptyFrame : Frame := ⟨lang,[]⟩
def rawArray : List Raw → RawArgs
  | [] => .nil
  | a::as => .cons a (rawArray as)
def x (d : Key) (s : String) : Raw := .variable lang d s
def lit (v : Val) : Raw := .literal lang v.domain v
def i (n : Int) := lit (known I (.integer n))
def q (n : Rat) := lit (known D (.decimal n))
def b (v : Bool) := lit (known B (.boolean v))
def sup (pos neg : Bool) := lit (known S (.support pos neg))
def apply (op : Op) (d : Key) (xs : List Raw) := Raw.apply lang d (code op) (rawArray xs)
def quotient : Raw := apply (.arithmetic .div) D [x I "n",x D "denominator"]
def directComparison (op : Comparison) (y : Raw) (bound : Rat) : Raw := apply (.comparison op) B [y,q bound]
def lift (v : Raw) : Raw := apply .liftKnown S [v]
def qualify (v : Raw) : Raw := apply .qualifies B [v]
def status (v : Raw) : Raw := apply .status E [v]
def term : Raw :=
  qualify (apply .supportAnd S [sup true false,lift (apply .boolAnd B
      [apply .boolNot B [b false],directComparison .le quotient 0])])
def admitted (p : Profile) (env : List Declaration) (r : Raw) := (decode p env r).isSome
def allClosed (p : Profile) (env : List Declaration) (f : Frame) (r : Raw) (expected : Val) : Bool :=
  admitted p env r && decide (denoteClosed p env f r=expected) &&
    decide (runClosedRaw p env f r=expected) &&
    decide ((denoteClosed p env f r).domain=rawDomain r) &&
    decide (AbstractFields.publicExpression p f ⟨AbstractFields.flatten r,env⟩=some expected)
def compute (tree : Raw) (want : Val) := allClosed prof [] emptyFrame tree want
def testKnownCases : List (String × Bool) :=
 [("exact-ordered-open-term", allClosed prof fields (frame (known I (.integer (-3))) (known D (.decimal 2))) term (known B (.boolean true))),
  ("positive-not-qualified", allClosed prof fields (frame (known I (.integer 3)) (known D (.decimal 2))) term (known B (.boolean false))),
  ("zero-divisor-invalid-through-pipeline", allClosed prof fields (frame (known I (.integer 3)) (known D (.decimal 0))) term (invalid B)),
  ("invalid-not-existential-false", allClosed prof fields (frame (known I (.integer 3)) (known D (.decimal 0))) (status term) (known E (.statusEnum .invalid))),
  ("nested-rounding", compute (apply (.arithmetic .mul) D [apply (.arithmetic .div) D [i 1,q 3],i 3]) (known D (.decimal (99/100)))),
  ("operand-order-sub", compute (apply (.arithmetic .sub) I [i 2,i 9]) (known I (.integer (-7)))),
  ("add-integers", compute (apply (.arithmetic .add) I [i (-5),i 9]) (known I (.integer 4))),
  ("heterogeneous-exact-overload", compute (apply (.arithmetic .div) D [i 1,q 2]) (known D (.decimal (1/2)))),
  ("support-conflict", compute (qualify (sup true true)) (known B (.boolean false))),
  ("support-absence-of-bits-is-known", compute (status (sup false false)) (known E (.statusEnum .known))),
  ("support-unknown-is-nonknown", compute (status (lit (nonknown S .unknown))) (known E (.statusEnum .unknown))),
  ("support-or-not-a-shortcut", compute (apply .supportOr S [sup true false,lit (nonknown S .withheld)]) (nonknown S .withheld)),
  ("support-not-swaps", compute (apply .supportNot S [sup false true]) (known S (.support true false))),
  ("bool-or-not-a-shortcut", compute (apply .boolOr B [b true,lit (nonknown B .invalid)]) (invalid B)),
  ("selected-conditional-not-forcing-invalid", compute (apply .cond B [b true,b false,lit (nonknown B .invalid)]) (known B (.boolean false))),
  ("unknown-condition-even-same-branch", compute (apply .cond B [lit (nonknown B .unknown),b true,b true]) (nonknown B .unknown)),
  ("false-lift-is-negative", compute (lift (b false)) (known S (.support false true))),
  ("explicit-no-payload-before-arithmetic", allClosed prof fields (frame (nonknown I .absent) (known D (.decimal 3))) (status term) (known E (.statusEnum .unknown))),
  ("plain-variable-preserves-explicit-absence", allClosed prof fields (frame (nonknown I .absent) (known D (.decimal 3)))
      (status (x I "n")) (known E (.statusEnum .absent))),
  ("complete-frame-order-independent", allClosed prof fields
      ⟨lang,[⟨"denominator",known D (.decimal 2)⟩,⟨"n",known I (.integer (-3))⟩]⟩ term (known B (.boolean true))),
  ("fixed-exact-arithmetic-rejects-extraneous-fraction", allClosed exactProf [] ⟨exactLang,[]⟩
      (.apply exactLang D "div" (rawArray
        [.literal exactLang I (known I (.integer 1)), .literal exactLang D (known D (.decimal 3))])) (invalid D))]
def comparisonCases : List (String × Bool) :=
 let a := apply (.arithmetic .div) D [i 1,q 2]
 [(.eq,true),(.neq,false),(.lt,false),(.le,true),(.gt,false),(.ge,true)].map fun (c,expected) =>
   (code (.comparison c) ++ "-through-support", compute (qualify (lift (directComparison c a (1/2)))) (known B (.boolean expected)))

def testRejected : List (String × Bool) :=
 [("reversed-operand-pins-rejected", !admitted prof [] (apply (.arithmetic .div) D [q 2,i 1])),
  ("same-sort-different-domain-is-not-same-port", !admitted prof [] (apply (.arithmetic .sub) I [i 1,lit (known I₂ (.integer 1))])),
  ("unknown-nullary-signature-name-rejected", !admitted prof [] (.apply lang B "lookup" .nil)),
  ("not-a-Boolean-from-status-enum", !admitted prof [] (lift (status (b true)))),
  ("not-a-support-from-Boolean", !admitted prof [] (qualify (b true))),
  ("nonknown-payload-rejected", !admitted prof [] (lit ⟨B,.unknown,some (.boolean false)⟩)),
  ("malformed-dead-branch-rejected", !admitted prof [] (apply .cond B [b true,b true,x B "foreign"])),
  ("public-denotation-never-skips-malformed-syntax", decide
     (denoteClosed prof [] emptyFrame (apply .cond B [b true,b true,x B "foreign"]) = invalid B)),
  ("distinct-language-edition-rejected", !admitted prof [] (.literal (lk "draft-edition" catalogueSHA) B (known B (.boolean true)))),
  ("foreign-record-kind-not-a-value-domain", let bad := {I with recordKind := "Principal"}
       !admitted {prof with domains:=prof.domains ++ [(bad,.integer)]} [⟨"n",bad⟩] (x bad "n")),
  ("absent-static-domain-rejects-variable", let bad := {I with revisionId := "r3"}
       !admitted prof [⟨"n",bad⟩] (x bad "n")),
  ("rounding-profile-edition-cannot-substitute", !admitted exactProf [] (apply (.arithmetic .div) D [i 1,q 3])),
  ("wrong-variable-domain-revision", !admitted prof fields (x I₂ "n")),
  ("duplicate-declaration-name-rejected", !admitted prof (fields ++ [⟨"n",I⟩]) (x I "n")),
  ("missing-bound-value-frame-not-complete", decide (denoteClosed prof fields emptyFrame term=invalid B)),
  ("extra-bound-value-frame-not-complete", decide (denoteClosed prof fields
     ⟨lang,[⟨"n",known I (.integer 1)⟩,⟨"denominator",known D (.decimal 2)⟩,⟨"extra",known B (.boolean true)⟩]⟩ term=invalid B)),
  ("duplicate-bound-value-frame-not-complete", decide (denoteClosed prof fields
     ⟨lang,[⟨"n",known I (.integer 1)⟩,⟨"denominator",known D (.decimal 2)⟩,⟨"n",known I (.integer 1)⟩]⟩ term=invalid B)),
  ("binding-same-sort-wrong-revision", decide (denoteClosed prof fields (frame (known I₂ (.integer 1)) (known D (.decimal 2))) term=invalid B)),
  ("duplicate-signature-occurrence-ambiguous", !admitted
      {prof with routes:=prof.routes ++ [route (.arithmetic .div) [I,D] D]} [] (apply (.arithmetic .div) D [i 1,q 2]))]

def statusRank (a b : Status) : Status :=
  if a=.invalid ∨ b=.invalid then .invalid
  else if a=.withheld ∨ b=.withheld then .withheld
  else if a=.known ∧ b=.known then .known else .unknown

def mkFor (k : Key) (s : Status) (v : Payload) :=
  if s=.known then known k v else nonknown k s

def testStatusMatrix : List (String × Bool) :=
  witnessStatuses.flatMap fun a =>
    witnessStatuses.map fun bstate =>
      let f := frame (mkFor I a (.integer (-1))) (mkFor D bstate (.decimal 2))
      let want := statusRank a bstate
      (statusCode a ++ "/" ++ statusCode bstate,
        allClosed prof fields f term (if want=.known then known B (.boolean true) else nonknown B want) &&
        allClosed prof fields f (status term) (known E (.statusEnum want)))

def depthTerm : Nat → Raw → Raw
  | 0, y => y
  | n+1, y => depthTerm n (apply (.arithmetic .add) I [y,i 1])
def testDepth : List (String × Bool) :=
  [1,8,32,64,128].map fun n =>
    ("strict-depth-" ++ toString n, compute (depthTerm n (lit (invalid I))) (invalid I))

def fieldNegatives : List (String × Bool) :=
  let bad : AbstractFields.Expr := .fields "literal" B lang (some (known B (.boolean true)))
    none (some "if") .nil []
  let unknown : AbstractFields.Expr := .fields "literal" B lang (some (known B (.boolean true)))
    none none .nil ["range"]
  let fieldDead : AbstractFields.Expr := .fields "apply" B lang none none (some "if")
    (.cons (AbstractFields.flatten (b true)) (.cons (AbstractFields.flatten (b true)) (.cons unknown .nil))) []
  [("abstract-layout-mixed-variant-rejected", (AbstractFields.decodeFields prof ⟨bad,[]⟩).isNone),
   ("abstract-layout-metadata-outside-subset-rejected", (AbstractFields.decodeFields prof ⟨unknown,[]⟩).isNone),
   ("abstract-layout-dead-branch-malformed-rejected", (AbstractFields.publicExpression prof emptyFrame ⟨fieldDead,[]⟩).isNone)]

def mainCases := testKnownCases ++ comparisonCases ++ testRejected ++ testStatusMatrix ++ testDepth ++ fieldNegatives
end UIF.SharedDenotation.Witnesses

def main : IO UInt32 := do
  let cases := UIF.SharedDenotation.Witnesses.mainCases
  let failed := cases.filter (fun x => !x.2)
  for (name,pass) in cases do
    IO.println ((if pass then "PASS " else "FAIL ") ++ name)
  IO.println s!"total={cases.length} failures={failed.length}"
  return if failed.isEmpty then 0 else 1

