// RC4.2 corrected finite model with Unicode scalar ordering; Node 18+.
import {readFileSync} from 'node:fs';
function qualify(c){
 const tests=[],cp=x=>JSON.parse(JSON.stringify(x)),stable=x=>x===null||typeof x!=="object"?JSON.stringify(x):Array.isArray(x)?"["+x.map(stable).join(",")+"]":"{"+Object.keys(x).sort().map(k=>JSON.stringify(k)+":"+stable(x[k])).join(",")+"}",eq=(a,b)=>stable(a)===stable(b),uniq=a=>new Set(a.map(stable)).size===a.length;
 const t=(id,contract,description,actual,expected,cases=1)=>tests.push({id,contract,description,actual,expected,cases,pass:eq(actual,expected)});
 const en=n=>c.enumerations.filter(x=>x.name===n).map(x=>x.value),facets=en("DisclosureFacet"),sorts=en("TypeKind"),status=en("ValueStatus");
 if(!eq(sorts,["entity","relation","value","interface"])||facets.length!==9)throw Error("unexpected vocabulary");
 // Exact synthetic declaration population. These are intended concrete TypeDefinition fixtures, not all record families.
 const types=[
 {id:"Interface",kind:"interface",abstract:true,identity:"none",rigidity:"nonRigid",parents:[],disjoint:[]},
 {id:"Person",kind:"entity",abstract:false,identity:"person-key",rigidity:"rigid",parents:["Interface"],disjoint:["Project"]},
 {id:"Project",kind:"entity",abstract:false,identity:"project-key",rigidity:"rigid",parents:["Interface"],disjoint:[]},
 {id:"Member",kind:"entity",abstract:false,identity:"person-key",rigidity:"antiRigid",parents:["Person"],disjoint:[],classification:"role"},
 {id:"Membership",kind:"relation",abstract:false,identity:"membership-key",rigidity:"nonRigid",parents:["Interface"],disjoint:[]},
 {id:"Count",kind:"value",abstract:false,identity:"structural",rigidity:"rigid",parents:[],disjoint:[]}
 ];
 const model={types,subjects:[{id:"person:1",type:"Person",roles:[{type:"Member",context:"work"}]},{id:"project:1",type:"Project",roles:[]}],relations:[{id:"membership:1",type:"Membership",person:"person:1",project:"project:1",context:"work"}],values:[{type:"Count",value:1}],contexts:["work","home"]};
 function ontology(m){
  if(!uniq(m.types.map(x=>x.id))||!uniq(m.subjects.map(x=>x.id))||!uniq(m.relations.map(x=>x.id)))return false;
  const tb=new Map(m.types.map(x=>[x.id,x]));function closure(id,stack=[]){if(stack.includes(id)||!tb.has(id))throw Error("cycle or missing parent");return new Set([id,...tb.get(id).parents.flatMap(p=>[...closure(p,[...stack,id])])])}
  try{
   for(const x of m.types){if(!sorts.includes(x.kind)||x.kind==="interface"&&(!x.abstract||x.identity!=="none")||x.kind==="value"&&x.identity!=="structural"||!uniq(x.parents)||!uniq(x.disjoint))return false;const cl=closure(x.id);
    for(const p of x.parents){const y=tb.get(p);if(y.kind!==x.kind&&y.kind!=="interface"||x.kind==="interface"&&y.kind!=="interface"||y.identity!=="none"&&x.identity!==y.identity||x.rigidity==="rigid"&&y.rigidity==="antiRigid")return false}
    for(const d of x.disjoint)if(!tb.has(d)||x.id>=d)return false;
    for(const d of m.types)if(cl.has(d.id)&&d.disjoint.some(z=>cl.has(z)))return false;
   }
   const witness=new Set();
   for(const s of m.subjects){const x=tb.get(s.type);if(!x||x.kind!=="entity"||x.abstract||x.classification==="role")return false;witness.add(s.type);
    for(const r of s.roles){const y=tb.get(r.type);if(!y||y.abstract||y.classification!=="role"||!closure(r.type).has(s.type)||!m.contexts.includes(r.context)||!m.relations.some(z=>z.person===s.id&&z.context===r.context))return false;witness.add(r.type)}
   }
   for(const r of m.relations){const x=tb.get(r.type);if(!x||x.kind!=="relation"||x.abstract||!m.subjects.some(s=>s.id===r.person&&closure(s.type).has("Person"))||!m.subjects.some(s=>s.id===r.project&&closure(s.type).has("Project"))||!m.contexts.includes(r.context))return false;witness.add(r.type)}
   for(const v of m.values){const x=tb.get(v.type);if(!x||x.kind!=="value"||x.abstract||!Number.isInteger(v.value)||v.value<0)return false;witness.add(v.type)}
   return m.types.filter(x=>!x.abstract).every(x=>witness.has(x.id));
  }catch{return false}
 }
 t("O1","C21","Joint nonvacuous witness for five declared concrete types; abstract interface not directly instantiated",ontology(model),true);
 const mutations=[["parent cycle",m=>m.types[1].parents.push("Member")],["kind mismatch",m=>m.types[5].parents.push("Person")],["identity replacement",m=>m.types[3].identity="other"],["abstract interface instance",m=>m.subjects[0].type="Interface"],["missing dependent relation",m=>m.relations=[]],["absent concrete value witness",m=>m.values=[]],["new role subject",m=>m.subjects[0].type="Member"],["incompatible inherited identity",m=>m.types[3].parents=["Person","Project"]],["invalid relation role target",m=>m.relations[0].project="person:1"]];
 mutations.forEach(([desc,mut],i)=>{const m=cp(model);mut(m);t("O"+(i+2),"C21",desc,ontology(m),false)});
 // Finite typed value algebra: exact integer/Boolean/text, support, references, list/set/bag/map, nonknown. No coercion.
 const scalarText=x=>typeof x==="string"&&Array.from(x).every(ch=>{const k=ch.codePointAt(0);return k<0xd800||k>0xdfff});
 const order=(x,y)=>x<y?-1:x>y?1:0;
 const ref=(n,k,l,r)=>({namespace:n,kind:k,logicalId:l,revisionId:r}),d={b:"boolean",i:"integer",s:"text",support:"logicalSupport",ref:"reference",li:"list",se:"set",ba:"bag",ma:"map"};
 const V=(domain,payload)=>({domain,status:"known",payload}),N=(domain,status)=>({domain,status});
 const scalar=[V("b",false),V("b",true),V("i",0),V("i",1),V("s","A"),V("s","a"),V("support",{positive:false,negative:false}),V("support",{positive:true,negative:true}),V("ref",ref("N","Instance","p","r1")),V("ref",ref("N","Instance","p","r2")),...status.filter(x=>x!=="known").map(x=>N("i",x))];
 // Declared domain profiles in this finite fragment: any known/nonknown value may be nested in list/bag/map values; set/map keys require known equality.
 function key(v){return JSON.stringify(project(v))}
 function project(v){
  if(!Object.hasOwn(d,v.domain)||!status.includes(v.status)||Object.keys(v).length!==(v.status==="known"?3:2)||v.status==="known"&&!Object.hasOwn(v,"payload")||v.status!=="known"&&Object.hasOwn(v,"payload"))throw Error("invalid value");
  if(v.status!=="known")return [v.domain,v.status];
  const x=v.payload,k=d[v.domain];
  if(k==="boolean"&&typeof x==="boolean"||k==="integer"&&Number.isSafeInteger(x)||k==="text"&&scalarText(x))return [v.domain,v.status,x];
  if(k==="logicalSupport"&&x&&typeof x.positive==="boolean"&&typeof x.negative==="boolean"&&Object.keys(x).length===2)return [v.domain,v.status,[x.positive,x.negative]];
  if(k==="reference"&&x&&Object.keys(x).length===4&&["namespace","kind","logicalId","revisionId"].every(q=>scalarText(x[q])&&x[q].length))return [v.domain,v.status,[x.namespace,x.kind,x.logicalId,x.revisionId]];
  if(["list","set","bag"].includes(k)&&Array.isArray(x)){const a=x.map(project);if(k==="set"&&(x.some(v=>v.status!=="known")||!uniq(a)))throw Error("set equality");if(k!=="list")a.sort((a,b)=>order(JSON.stringify(a),JSON.stringify(b)));return [v.domain,v.status,a]}
  if(k==="map"&&Array.isArray(x)){if(x.some(p=>!Array.isArray(p)||p.length!==2||p[0].status!=="known"))throw Error("map key");const a=x.map(([k,v])=>[project(k),project(v)]);if(!uniq(a.map(p=>p[0])))throw Error("duplicate map key");a.sort((a,b)=>order(JSON.stringify(a[0]),JSON.stringify(b[0])));return [v.domain,v.status,a]}
  throw Error("invalid payload");
 }
 function inverse(a){const [domain,status,p]=a;if(status!=="known")return {domain,status};let x=p,k=d[domain];if(k==="logicalSupport")x={positive:p[0],negative:p[1]};if(k==="reference")x={namespace:p[0],kind:p[1],logicalId:p[2],revisionId:p[3]};if(["list","set","bag"].includes(k))x=p.map(inverse);if(k==="map")x=p.map(([k,v])=>[inverse(k),inverse(v)]);return V(domain,x)}
 // Independent relational equality: no canonicalization used. Unordered collections matched by bijection, retaining multiplicity.
 function equal(a,b){if(a.domain!==b.domain||a.status!==b.status)return false;if(a.status!=="known")return true;const x=a.payload,y=b.payload,k=d[a.domain];
  if(["list","set","bag"].includes(k)){if(x.length!==y.length)return false;if(k==="list")return x.every((v,i)=>equal(v,y[i]));const remain=[...y];return x.every(v=>{const i=remain.findIndex(z=>equal(v,z));if(i<0)return false;remain.splice(i,1);return true})}
  if(k==="map")return x.length===y.length&&x.every(([k,v])=>y.some(([l,w])=>equal(k,l)&&equal(v,w)));
  if(k==="reference")return ["namespace","kind","logicalId","revisionId"].every(k=>x[k]===y[k]);
  if(k==="logicalSupport")return x.positive===y.positive&&x.negative===y.negative;
  return x===y;
 }
 // Generate finite domain (depth <= 2); exhaustive pair comparison across scalar and length-two collections, nested map/list examples.
 const vals=[...scalar,V("li",[]),V("se",[]),V("ba",[]),V("ma",[])];
 for(const x of scalar)for(const y of scalar){vals.push(V("li",[x,y]),V("ba",[x,y]));if(x.status==="known"&&y.status==="known"&&!equal(x,y))vals.push(V("se",[x,y]),V("ma",[[x,y]]))}
 vals.push(V("ma",[[V("ref",ref("N","Instance","p","r1")),V("ba",[V("i",1),V("i",1)])]]),V("li",[V("se",[V("i",0),V("i",1)]),V("ma",[[V("s","A"),V("support",{positive:true,negative:true})]])]));
 const images=vals.map(project),reconstructed=images.map(inverse);
 let failures=[];for(let i=0;i<vals.length;i++)if(!equal(vals[i],reconstructed[i])||!eq(project(reconstructed[i]),images[i]))failures.push(i);
 t("P1","C27","Both inverse laws on generated values",failures,[],vals.length*2);
 let pairBad=[],pairs=0;const codes=images.map(JSON.stringify);for(let i=0;i<vals.length;i++)for(let j=i;j<vals.length;j++){pairs++;if(equal(vals[i],vals[j])!==(codes[i]===codes[j]))pairBad.push([i,j])}
 t("P2","C27","Independent semantic equality iff projected equality across generated pairs",pairBad,[],pairs);
 const invalid=[V("se",[V("i",1),V("i",1)]),V("ma",[[V("i",1),V("i",0)],[V("i",1),V("i",1)]]),V("b",1),{domain:"i",status:"unknown",payload:1},{domain:"i",status:"known"},V("ref",{namespace:"N",kind:"Instance",logicalId:"p"}),V("i",1.5)];
 const reject=v=>{try{project(v);return false}catch{return true}};
 t("P3","C03/C28/C31","Malformed and ambiguous values rejected",invalid.map(reject),invalid.map(()=>true),invalid.length);
 t("P4","C26/C34","Exact distinct revisions remain distinct",equal(scalar[8],scalar[9]),false);
 // Disclosure: independent fixed public slots and release policy. Finite state holds existence and one secret bit; other facets are distinct synthetic labels.
 // Dependent releases require existence release in this profile; derived release is explicit or computed solely from allowed payload.
 const baseFacets=facets.filter(f=>f!=="existence"&&f!=="derivedResult"),slots=["a","b"],states=[];
 const local=[{exists:false},{exists:true,bit:0},{exists:true,bit:1}];
 for(const a of local)for(const b of local)states.push({a,b});
 function field(s,f){if(!s.exists)return null;switch(f){case "identity":return s.bit?"I1":"I0";case "payload":return s.bit;case "status":return s.bit?"known":"invalid";case "cardinality":return s.bit+1;case "provenance":return s.bit?"P1":"P0";case "digest":return s.bit?"D1":"D0";case "relationship":return s.bit?"R1":"R0";default:throw Error("facet")}}
 function permitted(policy){return policy.grant&&policy.complete&&policy.decision==="permit"&&policy.scope&&policy.obligations}
 function released(p,f){return permitted(p)&&p.facets.includes(f)&&(f==="existence"||f==="derivedResult"||p.facets.includes("existence"))}
 const der=s=>slots.reduce((a,k)=>a+(s[k].exists?s[k].bit:0),0);
 function observation(s,p){
  const rows=slots.map(k=>{const x=s[k],fields={};for(const f of baseFacets)fields[f]=!released(p,f)?{status:"withheld"}:!x.exists?{status:"absent"}:{status:"known",value:field(x,f)};
   return {slot:k,existence:!released(p,"existence")?{status:"withheld"}:{status:"known",value:x.exists},fields}});
  // Visible population count only, never secret total. Explicit release of derived aggregate is an independent policy decision.
  return {rows,visibleExistenceCount:rows.filter(r=>r.existence.status==="known"&&r.existence.value).length,derived:released(p,"derivedResult")?{status:"known",value:der(s)}:released(p,"payload")?{status:"known",value:slots.reduce((a,k)=>a+(s[k].exists?s[k].bit:0),0)}:{status:"withheld"}};
 }
 // Low-equivalence checked directly against the released source components, not by calling the projection.
 function lowEqual(a,b,p){
  if(!permitted(p))return true;
  if(p.facets.includes("existence"))for(const k of slots){if(a[k].exists!==b[k].exists)return false;for(const f of baseFacets)if(p.facets.includes(f)&&a[k].exists&&field(a[k],f)!==field(b[k],f))return false}
  if(p.facets.includes("derivedResult")&&der(a)!==der(b))return false;return true
 }
 let dc=0,db=[],denied=0,validPolicies=0;
 for(let mask=0;mask<2**facets.length;mask++){
  const fs=facets.filter((_,i)=>mask&(1<<i));
  for(const allowed of [false,true]){const p={grant:allowed,complete:true,decision:"permit",scope:true,obligations:true,facets:fs};validPolicies++;const observations=states.map(s=>observation(s,p));for(let i=0;i<states.length;i++)for(let j=0;j<states.length;j++){if(!lowEqual(states[i],states[j],p))continue;dc++;if(!eq(observations[i],observations[j]))db.push({mask,allowed,i,j});if(!allowed)denied++}}
 }
 t("D1","C51","Two-run observer equivalence across all finite states and facet subsets, grant permitted or denied",db,[],dc);
 const policy={grant:true,complete:true,decision:"permit",scope:true,obligations:true,facets};
 const denyCases=[];for(const k of ["grant","complete","scope","obligations","decision"]){const p={...policy,[k]:k==="decision"?"indeterminate":false};for(const s of states){const o=observation(s,p);denyCases.push(o.rows.every(r=>r.existence.status==="withheld"&&Object.values(r.fields).every(x=>x.status==="withheld"))&&o.visibleExistenceCount===0&&o.derived.status==="withheld")}}
 t("D2","C51","Missing authority prerequisite withholds every facet",denyCases.every(Boolean),true,denyCases.length);
 t("D3","C51","Public slots do not reveal hidden existence or count",eq(observation(states[0],{...policy,facets:[]}),observation(states[8],{...policy,facets:[]})),true);
 t("D4","C51","Known absence distinguishable only under explicit existence release",observation(states[0],{...policy,facets:["existence"]}).rows[0].existence,{status:"known",value:false});
 // Candidate-specific audit of cross-catalogue normative consistency.
 const findings=[];
 const f=c.fields.find(x=>x.record==="PolicyRule"&&x.field==="decision"),binding=c.enumerations.filter(x=>x.name==="PolicyDecision"&&x.binding==="PolicyRule.decision");
 if(binding.some(x=>["notApplicable","indeterminate"].includes(x.value)))findings.push({id:"R506",classification:"declaration-level ambiguity",detail:"PolicyDecision enumeration bindings still associate derived notApplicable/indeterminate with PolicyRule.decision despite C38 and field meaning restricting declared effects. Clarify binding or introduce constrained effect domain; review all usages.",status:"OPEN"});
 const vd=c.fields.find(x=>x.record==="ValueDomain"&&x.field==="collection");if(vd.meaning.includes("list, set or map")&&!vd.meaning.includes("bag"))findings.push({id:"R507",classification:"stale field summary",detail:"ValueDomain.collection meaning omits bag although ValueSort and C27/C28/C41 include it. Reconcile normative field summary and ensure collection constraints include bag.",status:"OPEN"});
 const c51=c.contracts.find(x=>x.id==="C51");if(c51&&!c.structures.some(x=>x.name==="DisclosureRelease"||x.name==="DisclosureObservation"))findings.push({id:"R508",classification:"formalization obligation",detail:"C51 defines release and observation abstractly, but exact observation carrier, facet dependency closure, authorised derived release interpretation and external trust binding remain unspecified as a complete typed theory. Do not equate finite fixture with complete contract.",status:"OPEN"});

 const u=V("s","\u00e9"),v=V("s","e\u0301"),a=V("se",[u,v]),b=V("se",[v,u]);
 t("U1","C27","Distinct Unicode scalar sequences remain distinct and set permutation invariant",eq(project(a),project(b))&&equal(a,b),true);
 t("U2","C03/C27","Unpaired surrogate rejected",reject(V("s","\ud800")),true);
 t("U3","C27","Case and normalization remain distinct",equal(u,v),false);
 return {scope:"Bounded ontology, value algebra and observer semantics. Five concrete declared fixture types, not arbitrary TypeDefinitions or 97 record families. Value profiles omit full catalogue domains, reference resolution and semantic constraints; no whole-model equivalence. Text profile exact simple strings, integers safe finite values. Canonical ordering uses exact deterministic string ordering, not locale collation; unrestricted catalogue-wide canonicalization not established. Observer state uses two public slots and a single synthetic bit per subject; release policy externally fixed; no implementation channels or external authority proof. Findings are author findings, not independent review.",stats:{checks:tests.length,passed:tests.filter(t=>t.pass).length,failed:tests.filter(t=>!t.pass).map(t=>t.id),countedCases:tests.reduce((n,t)=>n+t.cases,0),concreteFixtureTypes:5,values:vals.length,valuePairs:pairs,observerStates:states.length,policyConfigurations:validPolicies,observerEquivalentPairs:dc,deniedEquivalentPairs:denied},tests,witness:{ontology:model,nestedValue:vals.at(-1),projection:images.at(-1),inverse:reconstructed.at(-1)},derivations:["Value inverse on admitted finite inductive grammar follows by structural induction: primitives preserve payload; list elementwise; set/bag match bijections after ordering, map unique keys and matched values. Requires canonical ordering consistent with equality; the finite execution does not prove unrestricted host collation adequacy.","Disclosure equality on fixed slots follows from equality of each released facet and the constant withheld observations. Counts depend only on observable existence; derived outputs either explicitly released or determined by released payload and existence. This is a conditional proof for the finite chosen observation interface only."],findings};
}
const r=qualify(JSON.parse(readFileSync(process.argv[2],'utf8')));console.log(JSON.stringify(r,null,2));if(r.stats.failed.length)process.exitCode=1;
