"""Checked projection of the C51 vocabulary from immutable normative inputs."""
import hashlib,json,sys
def pinned(path,sha):
    b=open(path,'rb').read()
    assert hashlib.sha1(f"blob {len(b)}\0".encode()+b).hexdigest()==sha
    return b
def unique(pairs):
    d={}
    for k,v in pairs:
        if k in d:raise ValueError("duplicate JSON key "+k)
        d[k]=v
    return d
c=json.loads(pinned(sys.argv[1],"5536de6da12f7cb0d86d8ce1dbf2e33ea11dd3e0"),object_pairs_hook=unique)
n=json.loads(pinned(sys.argv[2],"b50fa0b36cc4e9b4d81f0b4e0c0ad4eceafe271c"),object_pairs_hook=unique)
scope=pinned(sys.argv[3],"b9589ad8381b5e615871339d81bf88060175284d").decode()
(ndr112,)=[r for r in n["discoveries"] if r["id"]=="NDR-112"] if "discoveries" in n else [r for v in n.values() if isinstance(v,list) for r in v if isinstance(r,dict) and r.get("id")=="NDR-112"]
(ndr128,)=[r for v in n.values() if isinstance(v,list) for r in v if isinstance(r,dict) and r.get("id")=="NDR-128"]
assert "All material facets under C51" in ndr112["candidateInterpretation"]
assert "Same observer-scoped disclosure contracts" in ndr128["candidateInterpretation"]
assert "| NDR-112 | C51 |" in scope and "| NDR-128 | C51 |" in scope
(contract,)=tuple(x["contract"] for x in c["contracts"] if x["id"]=="C51")
assert "Candidate cannot define its own release population" in contract
assert "including visible shape, identities, status, cardinality, references, errors" in contract
assert "A sensitivity label or successful internal read alone is not permission" in contract
(f,)=tuple(x for x in c["structures"] if x["name"]=="DisclosureFrame")
assert [(x["field"],x["target"]) for x in f["components"]]==[
  ("observer","Principal"),("action","Action"),("sourceScope","Scope"),("destinationScope","Scope"),
  ("evaluation","EvaluationFrame"),("subject","TypedReference"),("path","ReferencePathSegment"),("facet","DisclosureFacet")]
fs=[x["value"] for x in c["enumerations"] if x["name"]=="DisclosureFacet" and x["binding"]=="DisclosureFrame.facet"]
assert fs==["existence","identity","payload","status","cardinality","provenance","digest","relationship","derivedResult"]
ss=[x["value"] for x in c["enumerations"] if x["name"]=="ValueStatus"]
assert ss==["known","unknown","absent","withheld","notApplicable","invalid"]
print("import DisclosureDenotation\n\nnamespace UIF.C51ProjectionVocabulary")
print("open UIF.DisclosureDenotation (Facet)")
print("def facets : List Facet := ["+",".join("."+x for x in fs)+"]")
print("def facetCode : Facet → String")
for f in fs:print(f"  | .{f} => "+json.dumps(f))
print("def readFacet : String → Option Facet")
for f in fs:print("  | "+json.dumps(f)+f" => some .{f}")
print("  | _ => none")
print("inductive Status where\n  | "+" | ".join(ss)+"\n  deriving DecidableEq")
print("def statusCode : Status → String")
for f in ss:print(f"  | .{f} => "+json.dumps(f))
print("def statusFromToken (i : Int) : Option Status :=")
for k,f in enumerate(ss):
    print(f"  {'if' if k==0 else 'else if'} i = {k} then some .{f}")
print("  else none")
print("end UIF.C51ProjectionVocabulary")
