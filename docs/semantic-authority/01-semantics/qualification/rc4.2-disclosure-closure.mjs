// Proposed C51 release closure and observer partition qualification; Node 18+.
import {readFileSync} from 'node:fs';
function qualify(c){
const facets=c.enumerations.filter(e=>e.name==="DisclosureFacet").map(e=>e.value),bits=facets.length,mask=xs=>xs.reduce((m,x)=>m|(1<<facets.indexOf(x)),0),members=m=>facets.filter((_,i)=>m&(1<<i)),full=(1<<bits)-1;
const E=mask(["existence"]),V=mask(["payload"]),I=mask(["identity"]),D=mask(["derivedResult"]);
// Fixed synthetic entailment graph; actual catalogue-wide information entailment remains an open formal obligation.
// Digest is treated as revealing payload in this synthetic finite domain; provenance/relationship reveal identity.
const prereq=Object.fromEntries(facets.map(f=>[f,f==="existence"||f==="derivedResult"?0:E|(["digest","cardinality"].includes(f)?V:["relationship","provenance"].includes(f)?I:0)]));
function closed(m){return members(m).every(f=>(m&prereq[f])===prereq[f])}
function release(m,authority){if(!authority.grant||!authority.complete||authority.decision!=="permit"||!authority.scope||!authority.obligations)return 0;let r=m;while(true){const next=members(r).reduce((n,f)=>(r&prereq[f])===prereq[f]?n|mask([f]):n,0);if(next===r)return r;r=next}}
const authority={grant:true,complete:true,decision:"permit",scope:true,obligations:true},tests=[],add=(id,description,actual,expected,cases)=>tests.push({id,description,actual,expected,cases,pass:JSON.stringify(actual)===JSON.stringify(expected)});
let bad=[],pairs=0;
for(let requested=0;requested<=full;requested++){const actual=release(requested,authority);let greatest=0;for(let candidate=0;candidate<=full;candidate++){if((candidate&requested)===candidate&&closed(candidate))greatest|=candidate;pairs++}if(actual!==greatest||!closed(actual)||(actual&requested)!==actual)bad.push({requested,actual,greatest})}
add("L01","Greatest dependency-closed subset of independently authorized facets; independent exhaustive subset oracle",bad,[],pairs);
let denied=[];for(let a=0;a<32;a++)for(let requested=0;requested<=full;requested++){const auth={grant:!!(a&1),complete:!!(a&2),decision:a&4?"permit":"indeterminate",scope:!!(a&8),obligations:!!(a&16)},actual=release(requested,auth);if(a!==31&&actual!==0)denied.push({a,requested})}
add("L02","Incomplete authority never releases any facet",denied,[],32*(full+1));
add("L03","Sensitive correlated outputs require prerequisites; explicit derived result separate",members(release(mask(["existence","digest","relationship","derivedResult"]),authority)),["existence","derivedResult"],1);
add("L04","All prerequisites present admits exact facets",members(release(mask(["existence","payload","digest"]),authority)),["existence","payload","digest"],1);
// Independent field states for each facet, excluding derived result. Fixed named public slot only.
const values=facets.filter(f=>f!=="existence"&&f!=="derivedResult");
const states=[{exists:false,fields:0},...Array.from({length:1<<values.length},(_,fields)=>({exists:true,fields}))];
const field=(s,f)=>f==="existence"?Number(s.exists):f==="derivedResult"?s.exists?((s.fields&1)+((s.fields>>1)&1)):0:s.exists?((s.fields>>values.indexOf(f))&1):null;
function obs(s,m){return facets.map(f=>m&mask([f])?["known",field(s,f)]:["withheld"])}
function eqLow(a,b,m){return members(m).every(f=>field(a,f)===field(b,f))}
let obad=[],classes=0,checks=0;
// Exhaustively partition finite states by independently specified released source components. Compare actual observations within each class.
for(let requested=0;requested<=full;requested++){const m=release(requested,authority),groups=[];for(const s of states){let g=groups.find(g=>eqLow(g[0],s,m));if(!g){g=[];groups.push(g)}g.push(s)}classes+=groups.length;for(const g of groups){const reference=JSON.stringify(obs(g[0],m));for(const s of g){checks++;if(JSON.stringify(obs(s,m))!==reference)obad.push({requested,state:s})}}}
add("L05","Observer equivalence with independently varying facet values and explicit release closure",obad,[],checks);
return {scope:"C51 finite mathematical release-dependency model, fixed independent authority and dependency graph, single fixed public query slot and 129 synthetic states. The dependency graph is an assumed finite profile, not a proof of actual semantic information entailment or an operational confidentiality claim. Explicit derived release is modeled independently; no dynamic query languages or channels. The greatest-closed-subset rule is a conservative proposed interpretation, not an amendment of normative candidate.",stats:{checks:tests.length,passed:tests.filter(t=>t.pass).length,countedCases:tests.reduce((a,t)=>a+t.cases,0),facetMasks:full+1,states:states.length,observerClasses:classes},tests,prereq:Object.fromEntries(Object.entries(prereq).map(([f,m])=>[f,members(m)])),derivation:"For a finite set of facets, repeatedly remove a facet whose prerequisites are missing. Every valid subset of the initial authorized set survives each removal by induction. The decreasing chain terminates after at most the number of facets in strict steps, is closed, and therefore is the greatest closed subset. Observer equivalence follows componentwise for the declared fixed interface; richer outputs need their own correspondence proof."};
}
const r=qualify(JSON.parse(readFileSync(process.argv[2],'utf8')));console.log(JSON.stringify(r,null,2));if(r.stats.passed!==r.stats.checks)process.exitCode=1;
