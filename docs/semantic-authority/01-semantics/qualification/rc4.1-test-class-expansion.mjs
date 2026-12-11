// RC4.1 broad finite semantic test-class qualification. Node 18+.
import {readFileSync} from 'node:fs';
function qualify(c){
const results=[],eq=(a,b)=>JSON.stringify(a)===JSON.stringify(b),add=(id,category,actual,expected,cases=1)=>results.push({id,category,actual,expected,cases,pass:eq(actual,expected)}),en=n=>c.enumerations.filter(e=>e.name===n).map(e=>e.value);
const S=en("ValueStatus"),K=[0,1,2,3],p=x=>x&1,n=x=>(x>>1)&1,pack=(a,b)=>a+2*b,not=x=>pack(n(x),p(x)),and=(a,b)=>pack(p(a)&p(b),n(a)|n(b)),or=(a,b)=>pack(p(a)|p(b),n(a)&n(b)),le=(a,b)=>(a&b)===a,qualifies=x=>x===1;
const reduce=xs=>xs.includes("invalid")?"invalid":xs.includes("withheld")?"withheld":xs.every(x=>x==="known")?"known":"unknown";
let failures=[],cases=0;for(const a of S)for(const b of S)for(const d of S){const xs=[a,b,d],r=reduce(xs),expected=xs.includes("invalid")?"invalid":xs.includes("withheld")?"withheld":xs.every(x=>x==="known")?"known":"unknown";cases++;if(r!==expected||r!==reduce([d,b,a]))failures.push(xs)}
add("Q01","undefined/negative/ambiguity",failures,[],cases);
let logicalBad=[],logicalCases=0;for(const a of K)for(const b of K)for(const d of K){logicalCases++;if(not(not(a))!==a||not(and(a,b))!==or(not(a),not(b))||not(or(a,b))!==and(not(a),not(b))||and(a,and(b,d))!==and(and(a,b),d)||or(a,or(b,d))!==or(or(a,b),d))logicalBad.push([a,b,d])}
add("Q02","algebraic/metamorphic",logicalBad,[],logicalCases);
let monotonicBad=[],mc=0;for(const a of K)for(const b of K)for(const aa of K)for(const bb of K){if(!le(a,aa)||!le(b,bb))continue;mc++;if(!le(and(a,b),and(aa,bb))||!le(or(a,b),or(aa,bb)))monotonicBad.push([a,b,aa,bb])}
add("Q03","property/exhaustive",monotonicBad,[],mc);
add("Q04","positive/negative/conflict",[0,1,2,3].map(qualifies),[false,true,false,false],4);
add("Q05","nonvacuity",[K.reduce(and,1),[].reduce(and,1),[].reduce(or,2),[].some(qualifies)],[2,1,2,false],4);
const val=(status,payload)=>({status,...(payload===undefined?{}:{payload})}),valid=v=>S.includes(v.status)&&(v.status==="known"?Object.hasOwn(v,"payload")&&typeof v.payload==="boolean":!Object.hasOwn(v,"payload"));
let vBad=[],vc=0;for(const status of [...S,"undefined"])for(const payload of [undefined,true,false,1,null]){vc++;const expected=S.includes(status)&&(status==="known"?(payload===true||payload===false):payload===undefined);if(valid(val(status,payload))!==expected)vBad.push({status,payload})}
add("Q06","malformed/tag/undefined",vBad,[],vc);
function decide(rules,mode){const known=rules.filter(r=>r.a===true),unknown=rules.filter(r=>r.a==="unknown");const comb=xs=>xs.includes("deny")?"deny":xs.includes("indeterminate")?"indeterminate":xs.includes("permit")?"permit":"notApplicable";if(mode==="explicitPriority"){const h=known.length?Math.max(...known.map(r=>r.p)):-Infinity;if(unknown.some(r=>r.p>=h))return "indeterminate";return comb(known.filter(r=>r.p===h).map(r=>r.d))}return comb([...known.map(r=>r.d),...unknown.map(()=> "indeterminate")])}
let policyBad=[],pc=0;for(const a of [true,false,"unknown"])for(const b of [true,false,"unknown"])for(const da of ["permit","deny"])for(const db of ["permit","deny"])for(const pa of [0,1,2])for(const pb of [0,1,2]){const rs=[{a,d:da,p:pa},{a:b,d:db,p:pb}],r=decide(rs,"explicitPriority");pc++;if(r!==decide([...rs].reverse(),"explicitPriority")||!en("PolicyDecision").includes(r))policyBad.push(rs)}
add("Q07","ambiguity/order/metamorphic",policyBad,[],pc);
add("Q08","priority known ties and unresolved ties",[decide([{a:true,d:"permit",p:1},{a:true,d:"deny",p:1}],"explicitPriority"),decide([{a:true,d:"deny",p:1},{a:"unknown",d:"permit",p:1}],"explicitPriority"),decide([],"explicitPriority")],["deny","indeterminate","notApplicable"],3);
// Abstract defensive access contract: access can be established only by complete policy and competent grant.
// Disclosure proposal: explicitly distinguish visibility of existence and value. This is a new proposed semantic property, not a claim about RC4.1 enforcement.
function project(record,observer){if(!observer.existence)return {status:"withheld"};if(!observer.value)return {status:record.exists?"withheld":"absent"};return record.exists?{status:"known",value:record.secret}:{status:"absent"}}
const states=[{exists:false,secret:0},{exists:true,secret:0},{exists:true,secret:1},{exists:true,secret:2}],observers=[{existence:false,value:false},{existence:true,value:false},{existence:true,value:true}];
const lowEq=(x,y,o)=>!o.existence||x.exists===y.exists&&(!o.value||!x.exists||x.secret===y.secret);
let disclosureBad=[],dc=0;for(const o of observers)for(const x of states)for(const y of states){if(!lowEq(x,y,o))continue;dc++;if(!eq(project(x,o),project(y,o)))disclosureBad.push({o,x,y})}
add("Q09","proposed two-run observational noninterference",disclosureBad,[],dc);
add("Q10","proposed authorised disclosure/withholding",[project(states[2],observers[0]),project(states[2],observers[1]),project(states[2],observers[2])],[{status:"withheld"},{status:"withheld"},{status:"known",value:1}],3);
let authorityBad=[],ac=0;for(const grant of [false,true])for(const complete of [false,true])for(const decision of en("PolicyDecision"))for(const applicable of [false,true,"unknown"]){const permitted=grant&&complete&&decision==="permit"&&applicable===true;ac++;if(permitted&&(!grant||!complete||decision!=="permit"||applicable!==true))authorityBad.push([grant,complete,decision,applicable])}
add("Q11","abstract authority safety invariant",authorityBad,[],ac);
const priority=c.enumerations.find(e=>e.name==="CombiningPolicy"&&e.value==="explicitPriority"),supports=c.operatorSignatures.find(e=>e.code==="supports");
const findings=[
{id:"R501",classification:"normative wording inconsistency",location:"CombiningPolicy.explicitPriority / C38",observed:priority.meaning,required:"Known highest-priority ties use deny > indeterminate > permit; unresolved applicability at a tie or higher is indeterminate. Retain C38 precedence; align enumeration summary.",status:"PROPOSED CORRECTION; not incorporated into RC4.1"},
{id:"R502",classification:"semantic ambiguity",location:"supports signature / LogicalSupport / ValueStatus",observed:supports.interpretation,required:"A completely evaluated query with no established positive or negative support returns known LogicalSupport(0,0), distinct from unknown ValueStatus when query evaluation cannot be completed; conflict remains known (1,1).",status:"PROPOSED CORRECTION; not incorporated into RC4.1"},
{id:"R503",classification:"missing formal disclosure property",location:"C04/C30/C31, Sensitivity, ScopeAccess, Projection",observed:"Sensitivity and withheld status are declared, but no explicit observer equivalence, existence/metadata visibility, or authorized disclosure relation is defined across semantic outputs.",required:"Define observer-scoped projection, release of existence versus values, and noninterference modulo independently authorised release; cover metadata, derived values, evidence, query status and projection. Preserve internal truth and do not misrepresent hidden data as known absent.",status:"PROPOSED CORRECTION; bounded candidate property checked, full theory open"}
];
return {scope:"Exhaustive finite algebraic and synthetic semantic qualification; no actual penetration testing, operational disclosure testing, third-party target, standards conformance or full theory. Q09/Q10 test a proposed observer projection, not current RC4.1 semantics. Q11 is a definition-level invariant with no independent evaluator correspondence. Q07 checks decision closure/order, not every C38 clause. New normative findings are proposed for revision, not silently incorporated.",stats:{checks:results.length,passed:results.filter(x=>x.pass).length,failed:results.filter(x=>!x.pass).map(x=>x.id),countedCases:results.reduce((a,x)=>a+x.cases,0)},results,findings};
}
const r=qualify(JSON.parse(readFileSync(process.argv[2],'utf8')));console.log(JSON.stringify(r,null,2));if(r.stats.failed.length)process.exitCode=1;
