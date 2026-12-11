// RC4.1 additional finite semantic qualification, Node 18+.
import {readFileSync} from 'node:fs';
function qualify(c){
 const cp=x=>JSON.parse(JSON.stringify(x)),canon=x=>x===null||typeof x!=="object"?JSON.stringify(x):Array.isArray(x)?"["+x.map(canon).join(",")+"]":"{"+Object.keys(x).sort().map(k=>JSON.stringify(k)+":"+canon(x[k])).join(",")+"}",eq=(a,b)=>canon(a)===canon(b),set=a=>new Set(a.map(canon)),same=(a,b)=>set(a).size===a.length&&set(b).size===b.length&&a.length===b.length&&a.every(x=>set(b).has(canon(x))),bad=reason=>({ok:false,reason});
 const tests=[];function t(id,desc,actual,expected,cases=1){tests.push({id,desc,actual,expected,cases,pass:eq(actual,expected)})}
 const en=n=>c.enumerations.filter(e=>e.name===n).map(e=>e.value);
 // C42: abstract pure state relation, no external effects.
 const subject={namespace:"N",kind:"Instance",logicalId:"x"},part="P",r1={...subject,id:"r1"},r2={...subject,id:"r2"},key=(partition,s)=>[partition,s.namespace,s.kind,s.logicalId],revMatches=(r,s)=>r&&["namespace","kind","logicalId"].every(k=>r[k]===s[k]);
 const selection=[{partition:part,subject,revision:r1}];
 function write(before,w){
  if(!w.partition||!w.subject||w.logicalId!==w.subject.logicalId||!same(before.map(r=>key(r.partition,r.subject)),before.map(r=>key(r.partition,r.subject))))return bad("target");
  const k=key(w.partition,w.subject),old=before.find(x=>eq(key(x.partition,x.subject),k));
  if(w.kind==="create"?old||w.expected!==null||!revMatches(w.proposed,w.subject):w.kind==="replace"?(!old||!eq(old.revision,w.expected)||!revMatches(w.expected,w.subject)||!revMatches(w.proposed,w.subject)||w.expected.id===w.proposed.id):w.kind==="retire"?(!old||!eq(old.revision,w.expected)||!revMatches(w.expected,w.subject)||w.proposed!==null):true)return bad("write variant");
  return {ok:true,after:[...before.filter(x=>!eq(key(x.partition,x.subject),k)),...(w.proposed?[{partition:w.partition,subject:w.subject,revision:w.proposed}]:[])]};
 }
 const w={partition:part,subject,logicalId:"x",kind:"replace",expected:r1,proposed:r2};
 const op={identity:["N","Operation","o1"],fingerprint:"input-A"},prior={...op,effect:"settled",receipt:"receipt-1"};
 function replay(p,o){if(!p||!eq(p.identity,o.identity))return {kind:"unallocated"};if(p.fingerprint!==o.fingerprint)return {kind:"conflict"};if(p.effect!=="settled"||!p.receipt)return {kind:"unresolved"};return {kind:"replay",receipt:p.receipt,attempts:0,receipts:0,writes:0}}
 t("42.1","Exact replace witness",write(selection,w).ok,true);
 let wCases=0,wErrors=[];for(const partition of ["P","Q"])for(const namespace of ["N","M"])for(const expected of [null,r1,r2])for(const proposed of [null,r1,r2,{...r2,kind:"Relation"}]){const x={...w,partition,subject:{...subject,namespace},expected,proposed},valid=partition==="P"&&namespace==="N"&&eq(expected,r1)&&eq(proposed,r2);wCases++;if(write(selection,x).ok!==valid)wErrors.push(x)}t("42.2","Exact target and revision combinations",wErrors,[],wCases);
 t("42.3","Replay retains prior receipt with zero new events",replay(prior,op),{kind:"replay",receipt:"receipt-1",attempts:0,receipts:0,writes:0});
 t("42.4","Fingerprint conflict and unresolved effect",[replay(prior,{...op,fingerprint:"B"}).kind,replay({...prior,effect:"unknown"},op).kind],["conflict","unresolved"],2);
 // C43: exact rational arithmetic and canonical dimensions, synthetic unit basis.
 const gcd=(a,b)=>b===0n?(a<0n?-a:a):gcd(b,a%b);
 function rat(n,d=1){n=BigInt(n);d=BigInt(d);if(!d)throw Error("zero denominator");if(d<0n){n=-n;d=-d}const g=gcd(n,d);return [n/g,d/g]}
 const plus=(a,b)=>rat(a[0]*b[1]+b[0]*a[1],a[1]*b[1]),neg=a=>[-a[0],a[1]],mul=(a,b)=>rat(a[0]*b[0],a[1]*b[1]),div=(a,b)=>rat(a[0]*b[1],a[1]*b[0]),str=a=>a.map(String).join("/");
 const K={dimension:[["temperature",1]],basis:"K",scale:rat(1),offset:rat(0),affine:true},C={...K,offset:rat(27315,100)},F={...K,scale:rat(5,9),offset:rat(45967,180)},metre={dimension:[["length",1]],basis:"m",scale:rat(1),offset:rat(0),affine:false};
 const goodUnit=u=>u.scale[0]>0n&&u.dimension.every(x=>Number.isInteger(x[1])&&x[1]!==0&&["temperature","length","time"].includes(x[0]))&&new Set(u.dimension.map(x=>x[0])).size===u.dimension.length;
 const compatible=(u,v)=>goodUnit(u)&&goodUnit(v)&&same(u.dimension,v.dimension)&&u.basis===v.basis;
 const conv=(x,k,u,v)=>!compatible(u,v)||!["absolute","difference"].includes(k)?null:div(plus(mul(x,u.scale),k==="absolute"?plus(u.offset,neg(v.offset)):rat(0)),v.scale);
 function addKind(a,b,op,affine){if(op==="+"&&a==="absolute"&&b==="absolute"&&affine||op==="-"&&a==="difference"&&b==="absolute")return null;return op==="-"&&a===b?"difference":a==="absolute"||b==="absolute"?"absolute":"difference"}
 t("43.1","Absolute and difference conversion",[str(conv(rat(0),"absolute",C,F)),str(conv(rat(5),"difference",C,F))],["32/1","9/1"]);
 let qCases=0,qBad=[];for(const u of [K,C,F])for(const v of [K,C,F])for(const k of ["absolute","difference"])for(let n=-8;n<=8;n++)for(let d=1;d<=5;d++){const x=rat(n,d);qCases++;if(str(conv(conv(x,k,u,v),k,v,u))!==str(x))qBad.push([n,d,k])}t("43.2","Exact rational unit roundtrip",qBad,[],qCases);
 t("43.3","Incompatible dimension and basis reject",[conv(rat(1),"absolute",C,metre),conv(rat(1),"difference",C,{...F,basis:"other"})],[null,null]);
 t("43.4","Affine addition/subtraction kind table",["+","-"].flatMap(o=>["absolute","difference"].flatMap(x=>["absolute","difference"].map(y=>addKind(x,y,o,true)))),[null,"absolute","absolute","difference","difference","absolute",null,"difference"],8);
 function vector(u,v,op){const m=new Map(u.dimension);for(const [k,n] of v.dimension)m.set(k,(m.get(k)||0)+(op==="*" ?n:-n));return [...m].filter(x=>x[1]!==0).sort((a,b)=>a[0].localeCompare(b[0]))}
 t("43.5","Dimensional exponent algebra",[vector(metre,metre,"*"),vector(metre,metre,"/")],[[["length",2]],[]]);
 // C45: independently fixed exact instance keys and evidence selection. Exclusion authority is an external fixture.
 const ak=s=>({normative:"REQ@1",subject:s,partition:"P",candidate:"B",context:"X",segment:[0,10]}),A=ak("a"),B=ak("b"),expected=[A,B];
 const qualified=[{key:A,spec:"s1",criterion:"ca",status:"pass",assessment:"aa"},{key:B,spec:"s1",criterion:"cb",status:"pass",assessment:"ab"}];
 const assessed=[{key:A,spec:"s1",criterion:"ca",assessment:"aa"},{key:B,spec:"s1",criterion:"cb",assessment:"ab"}];
 const exclusions=[{key:B,spec:"s1",criterion:"cb",id:"eB",applicable:false}];
 function coverage(rows){if(!same(rows.map(x=>x.key),expected))return bad("population");let pass=0;for(const r of rows){if(r.status==="pass"&&assessed.some(x=>eq(x.key,r.key)&&x.spec===r.spec&&x.criterion===r.criterion&&x.assessment===r.assessment)){pass++;continue}if(r.status==="excluded"&&exclusions.some(x=>eq(x.key,r.key)&&x.spec===r.spec&&x.criterion===r.criterion&&x.id===r.exclusion&&x.applicable===false))continue;return bad("assessment/exclusion")}return pass>0?{ok:true,pass}:bad("vacuous")}
 t("45.1","Both exact instances covered",coverage(qualified),{ok:true,pass:2});
 t("45.2","Exclusion bound to one subject",coverage([qualified[0],{...qualified[1],status:"excluded",exclusion:"eB"}]),{ok:true,pass:1});
 t("45.3","Cross-subject exclusion rejected",coverage([{...qualified[0],status:"excluded",exclusion:"eB"},qualified[1]]).ok,false);
 let cv=0,cb=[];const opts=[...qualified,{...qualified[1],status:"excluded",exclusion:"eB"},{...qualified[0],status:"excluded",exclusion:"eB"}];for(let mask=0;mask<16;mask++){const xs=opts.filter((_,i)=>mask&(1<<i));const valid=mask===3||mask===5;cv++;if(coverage(xs).ok!==valid)cb.push(mask)}t("45.4","Every subset of submitted instance variants",cb,[],cv);
 // C46: finite tagged nested tree; bag ordinals and keys explicit, no recursive metadata.
 function occurrences(x,p=[],out=[]){if(x.tag==="ref"){out.push({path:p,target:x.target});return out}if(x.tag==="metadata")return out;
  if(x.tag==="record")for(const k of Object.keys(x.fields).sort())occurrences(x.fields[k],[...p,{kind:"field",name:k}],out);
  else if(x.tag==="list")x.items.forEach((v,i)=>occurrences(v,[...p,{kind:"listIndex",index:i}],out));
  else if(x.tag==="set"){if(set(x.items).size!==x.items.length)throw Error("duplicate set");for(const v of [...x.items].sort((a,b)=>canon(a).localeCompare(canon(b))))occurrences(v,[...p,{kind:"setElement",key:canon(v)}],out)}
  else if(x.tag==="bag"){const n=new Map();for(const v of [...x.items].sort((a,b)=>canon(a).localeCompare(canon(b)))){const k=canon(v),i=n.get(k)||0;n.set(k,i+1);occurrences(v,[...p,{kind:"bagOccurrence",key:k,index:i}],out)}}
  else if(x.tag==="map"){if(set(x.entries.map(y=>y[0])).size!==x.entries.length)throw Error("duplicate map key");for(const [k,v] of [...x.entries].sort((a,b)=>canon(a[0]).localeCompare(canon(b[0]))))occurrences(v,[...p,{kind:"mapKey",key:canon(k)}],out)}
  else if(x.tag!=="literal")throw Error("tag");return out;
 }
 const ref=target=>({tag:"ref",target}),tree={tag:"record",fields:{list:{tag:"list",items:[ref("r1"),ref("r1")]},bag:{tag:"bag",items:[ref("r2"),ref("r1"),ref("r2")]},set:{tag:"set",items:[ref("r1"),ref("r2")]},map:{tag:"map",entries:[["b",ref("r2")],["a",ref("r1")]]},derived:{tag:"metadata",ref:ref("ignored")}}};
 const occ=occurrences(tree);t("46.1","All nine occurrences, distinct typed paths, metadata excluded",[occ.length,set(occ.map(x=>x.path)).size,occ.some(x=>x.target==="ignored")],[9,9,false]);
 let reversed=cp(tree);reversed.fields.bag.items.reverse();reversed.fields.set.items.reverse();reversed.fields.map.entries.reverse();t("46.2","Unordered nested projections invariant",occurrences(reversed),occ);
 let reList=cp(tree);reList.fields.list.items[1]=ref("r2");t("46.3","Ordered path change observed",eq(occurrences(reList),occ),false);
 const purposes=en("JustificationPurpose"),edges=[["accept","coverage","population"],["coverage","assessment","assessment"],["coverage","warrant","warrant"],["assessment","observation","evidence"],["assessment","verification","integrity"],["verification","observation","evidence"],["warrant","axiom","derivation"]],nodes=[...new Set(edges.flatMap(e=>e.slice(0,2)))],roots=["observation","axiom"];
 function graph(es){if(!same(es,edges)||es.some(e=>!purposes.includes(e[2])))return bad("dependency inventory");const active=new Set(),done=new Set();function visit(n){if(active.has(n))return false;if(done.has(n))return true;active.add(n);const out=es.filter(e=>e[0]===n);if(!out.length&&!roots.includes(n)||out.some(e=>!visit(e[1])))return false;active.delete(n);done.add(n);return true}return nodes.every(visit)?{ok:true}:bad("grounding")}
 t("46.4","Exact rooted dependency inventory",graph(edges).ok,true);t("46.5","Missing edge or cycle rejected",[graph(edges.slice(1)).ok,graph([...edges,["observation","accept","derivation"]]).ok],[false,false],2);
 // C47: known/unknown applicability and two levels of policy composition.
 const decisions=en("PolicyDecision"),combine=ds=>ds.includes("deny")?"deny":ds.includes("indeterminate")?"indeterminate":ds.includes("permit")?"permit":"notApplicable";
 function policy(p){const active=p.rules.filter(r=>r.applicable!==false).map(r=>({...r,decision:r.applicable===true?r.decision:"indeterminate"}));if(p.combiner==="explicitPriority"){if(!active.length)return "notApplicable";const max=Math.max(...active.map(r=>r.priority));return combine(active.filter(r=>r.priority===max).map(r=>r.decision))}return combine(active.map(r=>r.decision))}
 const P={id:"p1",combiner:"denyOverrides",precedence:9,rules:[{applicable:true,decision:"permit",priority:0}]},Q={id:"p2",combiner:"denyOverrides",precedence:1,rules:[{applicable:true,decision:"deny",priority:0}]};
 function frame(ps,grant){if(!same(ps.map(x=>x.id),["p1","p2"]))return bad("population");const d=combine(ps.map(policy));return {ok:grant&&d==="permit",decision:d}}
 t("47.1","Cross-policy denial dominates regardless of precedence",frame([P,Q],true),{ok:false,decision:"deny"});
 t("47.2","Omission cannot grant permission",frame([P],true).ok,false);
 let pc=0,pb=[];for(const a of decisions)for(const b of decisions)for(const grant of [false,true]){const ps=[{...P,rules:[{applicable:true,decision:a,priority:0}]},{...Q,rules:[{applicable:true,decision:b,priority:0}]}],expect=grant&&[a,b].includes("permit")&&![a,b].some(x=>x==="deny"||x==="indeterminate");pc++;if(frame(ps,grant).ok!==expect||!eq(frame(ps,grant),frame(ps.reverse(),grant)))pb.push([a,b,grant])}t("47.3","Complete policy decision grid and order independence",pb,[],pc);
 t("47.4","Unknown applicability may outrank known permit",policy({combiner:"explicitPriority",rules:[{applicable:true,decision:"permit",priority:1},{applicable:"unknown",decision:"deny",priority:2}]}),"indeterminate");
 // C49: exact binding to independently observed verifier result. No cryptographic verification is claimed.
 const stmt={purpose:"evidence",subject:["N","Artifact","a","r1"],digest:"d1",key:"k1",signedAt:4,algorithm:"test-profile",octets:[1,2]},observation={statement:stmt,procedure:"v1",resultArtifact:"observed-1",context:"X",valid:[4,9],result:"valid"};
 function authentic(s,v,at){return eq(s,observation.statement)&&eq(v,observation)&&at>=v.valid[0]&&at<v.valid[1]&&v.result==="valid"}
 t("49.1","Exact observed verification binding",authentic(stmt,observation,5),true);
 let ac=0,ab=[];for(const k of Object.keys(stmt)){const s=cp(stmt);s[k]=null;ac++;if(authentic(s,observation,5))ab.push(k)}t("49.2","Statement substitution rejected for every bound component",ab,[],ac);
 t("49.3","Candidate flag and expired observation cannot qualify",[authentic(stmt,{result:"valid"},5),authentic(stmt,observation,9)],[false,false],2);
 // C50: synthetic independently fixed complete determination journal, no resurrection.
 const dkey=["subject","evidence","criterion","X","B","procedure","trust"],d1={id:"d1",key:dkey,seq:1,recorded:1,assessed:1,valid:[1,10],result:"pass",supersedes:[],authorised:true},d2={id:"d2",key:dkey,seq:2,recorded:6,assessed:2,valid:[2,7],result:"fail",supersedes:["d1"],boundary:2,authorised:true},journal=[d1,d2];
 function effective(rows,expectedRows,v){if(!same(rows,expectedRows))return bad("incomplete population");const visible=rows.filter(x=>x.seq<=v.watermark&&x.recorded<=v.knownAt),by=new Map(visible.map(x=>[x.id,x]));if(by.size!==visible.length)return bad("duplicate identity");const suppressed=new Set();for(const x of visible){for(const p of x.supersedes){const old=by.get(p);if(!old||!eq(old.key,x.key)||!x.authorised||x.assessed<=old.assessed||x.boundary<x.assessed)return bad("supersession");if(x.boundary<=v.validAt)suppressed.add(p)}}const current=visible.filter(x=>eq(x.key,dkey)&&x.assessed<=v.validAt&&x.valid[0]<=v.validAt&&v.validAt<x.valid[1]&&!suppressed.has(x.id)),labels=[...new Set(current.map(x=>x.result))];return {ok:true,status:labels.length===0?"unknown":labels.length===1?labels[0]:"conflict",ids:current.map(x=>x.id).sort()}}
 t("50.1","Historical view and correction and no resurrection",[effective(journal,journal,{watermark:1,knownAt:4,validAt:4}).status,effective(journal,journal,{watermark:2,knownAt:6,validAt:4}).status,effective(journal,journal,{watermark:2,knownAt:8,validAt:8}).status],["pass","fail","unknown"],3);
 t("50.2","Omitted population rejected",effective([d1],journal,{watermark:2,knownAt:6,validAt:4}).ok,false);
 const competing={...d2,supersedes:[]};t("50.3","Conflicting unsuperseded determinations block",effective([d1,competing],[d1,competing],{watermark:2,knownAt:6,validAt:4}).status,"conflict");
 const unauth={...d2,authorised:false};t("50.4","Unauthorised supersession rejected",effective([d1,unauth],[d1,unauth],{watermark:2,knownAt:6,validAt:4}).ok,false);
 // Cross-contract synthetic assurance scenario, fixed target and fixtures. C43 value -> typed occurrence -> assessment/evidence -> exact coverage.
 const joint={write:w,operation:op,quantity:{amount:0,kind:"absolute",unit:"C",expected:"32/1"},tree,dependencyEdges:edges,verification:{statement:stmt,observation},determinations:journal,view:{watermark:1,knownAt:4,validAt:4},coverage:qualified,policies:[P,{...Q,rules:[{applicable:true,decision:"permit",priority:0}]}],grant:true};
 // Component linkage includes explicit correspondence between observed verification, selected determination, assessment and required coverage.
 const target={view:joint.view,receipt:"receipt-1",expectedOccurrenceTargets:occ.map(x=>x.target),statement:stmt,quantity:joint.quantity,assessment:qualified[0].assessment};
 function admit(m){if(!eq(m.view,target.view)||!eq(m.quantity,target.quantity))return bad("target pin");if(!write(selection,m.write).ok||replay(prior,m.operation).receipt!==target.receipt)return bad("write/replay");if(str(conv(rat(m.quantity.amount),m.quantity.kind,C,F))!==m.quantity.expected)return bad("quantity");if(!eq(occurrences(m.tree).map(x=>x.target),target.expectedOccurrenceTargets)||!graph(m.dependencyEdges).ok)return bad("occurrences/dependencies");if(!eq(m.verification.statement,target.statement)||!authentic(m.verification.statement,m.verification.observation,5))return bad("verification");const selected=effective(m.determinations,journal,m.view);if(!selected.ok||selected.status!=="pass")return bad("determination");if(!coverage(m.coverage).ok||m.coverage.find(x=>eq(x.key,A))?.assessment!==target.assessment)return bad("coverage");if(!frame(m.policies,m.grant).ok)return bad("policy");return {ok:true}}
 t("J1","Pinned linked synthetic scenario",admit(joint),{ok:true});
 const muts=[m=>m.write.partition="Q",m=>m.operation.fingerprint="changed",m=>m.quantity.expected="31/1",m=>m.tree.fields.list.items.pop(),m=>m.dependencyEdges.pop(),m=>m.verification.statement.digest="changed",m=>m.determinations.pop(),m=>m.coverage.pop(),m=>m.policies.pop(),m=>m.grant=false];
 let accepted=[],counterexamples=[];for(let mask=0;mask<2**muts.length;mask++){const m=cp(joint);muts.forEach((fn,k)=>{if(mask&(1<<k))fn(m)});const r=admit(m);if(r.ok)accepted.push(mask);if(mask&&!(mask&(mask-1)))counterexamples.push({mask,result:r})}t("J2","All joint mutation combinations under fixed target",accepted,[0],2**muts.length);
 return {scope:"Abstract finite mathematical relations and synthetic qualification fixtures for selected C42/C43/C45/C46/C47/C49/C50 clauses. No runtime implementation; no actual cryptographic verification, complete policy-rule semantics, external grant/assessment/observation authenticity, digest proof, complete typed path universe, product/division value algebra, full many-sorted theory or all requirements. C49 checks observed-result binding only. Independent fixtures are mathematical assumptions, not operational evidence. Joint test links selected values and gates, not complete derivational correspondence.",stats:{checks:tests.length,passed:tests.filter(x=>x.pass).length,failed:tests.filter(x=>!x.pass).map(x=>x.id),countedCases:tests.reduce((n,x)=>n+x.cases,0),jointCases:2**muts.length,jointAccepted:accepted.length},tests,witness:{selection,prior,expected,assessed,exclusions,observation,journal,joint,target,occurrences:occ},counterexamples};
}
const r=qualify(JSON.parse(readFileSync(process.argv[2],'utf8')));console.log(JSON.stringify(r,null,2));if(r.stats.failed.length)process.exitCode=1;
