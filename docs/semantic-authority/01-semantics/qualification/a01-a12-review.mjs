// UIF Phase 1 author-review oracle; Node.js 18+; no runtime or legacy dependency.
function run(){
 const results=[];const ck=(id,desc,actual,expected=true,scope="bounded conceptual oracle")=>results.push({id,description:desc,actual,expected,pass:JSON.stringify(actual)===JSON.stringify(expected),scope});
 const copy=x=>JSON.parse(JSON.stringify(x));const unique=a=>new Set(a).size===a.length;const equalSet=(a,b)=>unique(a)&&unique(b)&&a.length===b.length&&a.every(x=>b.includes(x));const valid=(i,t)=>Array.isArray(i)&&i.length===2&&i[0]<i[1]&&i[0]<=t&&t<i[1];
 function dag(nodes,edges){const done=new Set(),active=new Set();function visit(n){if(active.has(n))return false;if(done.has(n))return true;active.add(n);for(const [a,b] of edges)if(a===n&&!visit(b))return false;active.delete(n);done.add(n);return true}return nodes.every(visit)}
 function owns(edges){const m=new Map();for(const [p,c] of edges){if(!m.has(c))m.set(c,new Set());m.get(c).add(p)}return [...m.values()].every(s=>s.size<=1)&&dag([...new Set(edges.flat())],edges)}
 function temporalOwnership(edges){if(edges.some(e=>e.valid[0]>=e.valid[1]))return false;const points=[...new Set(edges.flatMap(e=>e.valid))];return points.every(t=>owns(edges.filter(e=>valid(e.valid,t)).map(e=>[e.parent,e.child])))}
 // This fragment deliberately selects a finite independently trusted overlay. It is not a runtime.
 function witness(){const trusted={candidate:"B1",profile:"P1",context:"X1",at:5,claims:{R1:["S1","S2"],R2:["S3"]},assessmentIDs:["A1","A2","A3"],author:"U1",grant:"G1",valid:[0,10],actions:["assess","warrant","attest","admit"],seed:true,prior:null};
 const model={candidate:"B1",profile:"P1",context:"X1",at:5,mode:"bootstrap",actor:"U1",grant:{id:"G1",actor:"U1",scope:"P1",valid:[0,10],actions:["assess","warrant","attest","admit"],delegable:false},claims:[{id:"R1",specs:["S1","S2"]},{id:"R2",specs:["S3"]}],criteria:[{id:"C1",spec:"S1",claim:"R1"},{id:"C2",spec:"S2",claim:"R1"},{id:"C3",spec:"S3",claim:"R2"}],assessments:[1,2,3].map(i=>({id:"A"+i,criterion:"C"+i,spec:"S"+i,candidate:"B1",context:"X1",at:3,valid:[3,8],result:"pass",grant:"G1",actor:"U1",evidence:["E"+i],supersedes:[]})),evidence:[1,2,3].map(i=>({id:"E"+i,criterion:"C"+i,candidate:"B1",context:"X1",collectedAt:2,valid:[2,8],integrity:true,applicable:true,sufficient:true})),warrants:[{claim:"R1",assumptions:true,premiseSAT:true,entails:true,depends:[]},{claim:"R2",assumptions:true,premiseSAT:true,entails:true,depends:[]}],ownership:[{parent:"P1",child:"R1",valid:[0,10]},{parent:"P1",child:"R2",valid:[0,10]},{parent:"R1",child:"S1",valid:[0,10]},{parent:"R1",child:"S2",valid:[0,10]},{parent:"R2",child:"S3",valid:[0,10]}],capacity:5,allocations:[{q:2,valid:[0,6]},{q:3,valid:[1,7]}],requiredInputs:["source","tool","config"],inputs:["source","tool","config"]};return {trusted,model}}
 function evaluate(trusted,m){const errors=[];const need=(c,s)=>{if(!c)errors.push(s)};let t=trusted.at;
 need(m.candidate===trusted.candidate&&m.profile===trusted.profile&&m.context===trusted.context&&m.at===t,"exact admission pins");
 need(m.mode==="bootstrap"&&trusted.seed&&!trusted.prior&&m.actor===trusted.author&&m.grant.id===trusted.grant&&m.grant.actor===trusted.author&&m.grant.scope===trusted.profile&&!m.grant.delegable&&valid(m.grant.valid,t)&&m.grant.valid[0]>=trusted.valid[0]&&m.grant.valid[1]<=trusted.valid[1]&&equalSet(m.grant.actions,trusted.actions),"bounded seed grant");
 need(equalSet(m.claims.map(c=>c.id),Object.keys(trusted.claims)),"closed claim population");
 need(equalSet(m.assessments.map(a=>a.id),trusted.assessmentIDs),"closed assessment population");
 need(unique(m.criteria.map(c=>c.id))&&unique(m.evidence.map(e=>e.id)),"unique identity");
 const amap=new Map(m.assessments.map(a=>[a.id,a]));const emap=new Map(m.evidence.map(e=>[e.id,e]));const sk=a=>[a.criterion,a.spec,a.candidate,a.context].join("|");
 const superEdges=[];for(const a of m.assessments){for(const id of a.supersedes){const old=amap.get(id);need(!!old&&sk(old)===sk(a)&&old.at<a.at,"valid same-key strictly later supersession");if(old)superEdges.push([a.id,id]);}}
 need(dag([...amap.keys()],superEdges),"acyclic supersession");
 const eligible=m.assessments.filter(a=>a.candidate===trusted.candidate&&a.context===trusted.context&&a.at<=t&&valid(a.valid,t));const suppressed=new Set(eligible.flatMap(a=>a.supersedes));const active=eligible.filter(a=>!suppressed.has(a.id));
 for(const claim of m.claims){const expected=trusted.claims[claim.id]||[];need(expected.length>0&&equalSet(claim.specs,expected),"nonempty exact spec population "+claim.id);const ww=m.warrants.filter(w=>w.claim===claim.id);need(ww.length===1&&ww[0].assumptions&&ww[0].premiseSAT&&ww[0].entails,"valid warrant "+claim.id);
 for(const spec of expected){const cs=m.criteria.filter(c=>c.spec===spec&&c.claim===claim.id);need(cs.length===1,"exact criterion instantiation "+spec);if(cs.length!==1)continue;const a=active.filter(a=>a.criterion===cs[0].id&&a.spec===spec);need(a.length>0&&a.every(x=>x.result==="pass"),"effective nonconflicting pass "+spec);for(const x of a){need(x.grant===trusted.grant&&x.actor===trusted.author&&valid(m.grant.valid,x.at),"assessment authority "+x.id);need(x.evidence.length>0&&unique(x.evidence)&&x.evidence.every(id=>{const e=emap.get(id);return e&&e.criterion===x.criterion&&e.candidate===trusted.candidate&&e.context===trusted.context&&e.collectedAt<=x.at&&valid(e.valid,x.at)&&valid(e.valid,t)&&e.integrity&&e.applicable&&e.sufficient}),"evidence exact/current/sufficient "+x.id);}}}
 need(dag(m.warrants.map(w=>w.claim),m.warrants.flatMap(w=>w.depends.map(v=>[w.claim,v])))&&m.warrants.every(w=>w.depends.every(v=>m.warrants.some(z=>z.claim===v))),"warrant DAG");
 need(temporalOwnership(m.ownership),"temporal exclusive ownership");
 const points=[...new Set(m.allocations.flatMap(a=>a.valid))];need(m.allocations.every(a=>a.q>0&&a.valid[0]<a.valid[1])&&points.every(t=>m.allocations.filter(a=>valid(a.valid,t)).reduce((s,a)=>s+a.q,0)<=m.capacity),"capacity on all segments");
 need(equalSet(m.inputs,m.requiredInputs),"closed input set");
 return {accepted:errors.length===0,errors};
 }
 const w=witness();ck("J01","Joint nonempty assurance/ownership/capacity/input witness",evaluate(w.trusted,w.model).accepted);
 const mutations=[
 ["J02","Omitted mandatory claim",m=>m.claims.pop()],
 ["J03","Omitted criterion spec",m=>m.claims[0].specs.pop()],
 ["J04","Duplicate criterion instance",m=>m.criteria.push({...m.criteria[0],id:"C4"})],
 ["J05","Criterion attributed to wrong parent claim",m=>m.criteria[0].claim="R2"],
 ["J06","Missing assessment",m=>m.assessments.pop()],
 ["J07","Expired assessment",m=>m.assessments[0].valid=[3,5]],
 ["J08","Future-dated assessment",m=>m.assessments[0].at=6],
 ["J09","Wrong assessment context",m=>m.assessments[0].context="X2"],
 ["J10","Wrong assessment baseline",m=>m.assessments[0].candidate="B2"],
 ["J11","Expired evidence",m=>m.evidence[0].valid=[2,5]],
 ["J12","Evidence collected after assessment",m=>m.evidence[0].collectedAt=4],
 ["J13","Evidence for another criterion",m=>m.evidence[0].criterion="C2"],
 ["J14","Insufficient evidence",m=>m.evidence[0].sufficient=false],
 ["J15","Grant scope changed",m=>m.grant.scope="P2"],
 ["J16","Seed grant delegated",m=>m.grant.delegable=true],
 ["J17","Grant scope expanded temporally",m=>m.grant.valid=[0,11]],
 ["J18","Candidate selects different profile",m=>m.profile="P2"],
 ["J19","Unwarranted implication",m=>m.warrants[0].entails=false],
 ["J20","Contradictory warrant premises",m=>m.warrants[0].premiseSAT=false],
 ["J21","Circular warrants",m=>{m.warrants[0].depends=["R2"];m.warrants[1].depends=["R1"]}],
 ["J22","Multiple owners in future segment",m=>m.ownership.push({parent:"R2",child:"S1",valid:[8,12]})],
 ["J23","Ownership cycle",m=>m.ownership.push({parent:"S1",child:"P1",valid:[1,2]})],
 ["J24","Future capacity oversubscription",m=>m.allocations.push({q:1,valid:[5,6]})],
 ["J25","Missing mandatory bootstrap input",m=>m.inputs.pop()],
 ["J26","Unknown assessment disposition",m=>m.assessments[0].result="unknown"],
 ["J27","Missing evidence reference",m=>m.assessments[0].evidence=[]],
 ["J28","Cross-criterion supersession",m=>{m.assessments[0].at=4;m.assessments[0].supersedes=["A2"]}],
 ["J29","Self-supersession",m=>m.assessments[0].supersedes=["A1"]],
 ["J30","Duplicate evidence identity",m=>m.evidence.push(copy(m.evidence[0]))]
 ];for(const [id,description,mutate] of mutations){const m=copy(w.model);mutate(m);const outcome=evaluate(w.trusted,m);ck(id,description+" rejected",outcome.accepted,false);results.at(-1).reasons=outcome.errors}
 const conflicting=copy(w);conflicting.trusted.assessmentIDs.push("A4");conflicting.model.assessments.push({...copy(conflicting.model.assessments[0]),id:"A4",result:"fail",at:4,valid:[4,8]});ck("J31","Complete population includes conflicting unsuperseded result",evaluate(conflicting.trusted,conflicting.model).accepted,false);
 conflicting.model.assessments[3].result="pass";conflicting.model.assessments[0].result="fail";conflicting.model.assessments[3].supersedes=["A1"];ck("J32","Explicit later same-key valid supersession resolves historical failure",evaluate(conflicting.trusted,conflicting.model).accepted);
 conflicting.model.assessments[3].supersedes=[];ck("J33","Same data without supersession remains conflict",evaluate(conflicting.trusted,conflicting.model).accepted,false);
 const hidden=copy(conflicting);hidden.model.assessments.pop();ck("J34","Submitted assessment list cannot hide conflict known to trusted overlay",evaluate(hidden.trusted,hidden.model).accepted,false);
 ck("J35","Adjacent half-open ownership transfers permitted",temporalOwnership([{parent:"A",child:"C",valid:[0,2]},{parent:"B",child:"C",valid:[2,4]}]));
 ck("J36","Overlapping ownership transfer rejected",temporalOwnership([{parent:"A",child:"C",valid:[0,3]},{parent:"B",child:"C",valid:[2,4]}]),false);
 // Exhaustive small temporal graphs: compare segment oracle with independent integer instant checks.
 const edgeChoices=[["a","b"],["b","c"],["c","a"],["a","c"]];const intervals=[[0,1],[1,2],[0,2]];let graphs=0,disagreements=0;
 for(let bits=0;bits<4**edgeChoices.length;bits++){let q=bits,es=[];for(const [p,c] of edgeChoices){let v=q%4;q=Math.floor(q/4);if(v)es.push({parent:p,child:c,valid:intervals[v-1]})}graphs++;let brute=[0,1].every(t=>owns(es.filter(e=>valid(e.valid,t)).map(e=>[e.parent,e.child])));if(brute!==temporalOwnership(es))disagreements++}ck("J37","Temporal segment check agrees with discrete instant oracle on "+graphs+" graphs",disagreements,0);
 // A11: lossless projection under explicitly declared restrictions. Encode n-ary association as
 // identity-bearing relation and role-binding nodes, not binary participant-pair edges.
 const norm=x=>JSON.stringify({id:x.id,revision:x.revision,type:x.type,context:x.context,valid:x.valid,bindings:x.bindings.slice().sort((a,b)=>a.id.localeCompare(b.id)).map(b=>({id:b.id,role:b.role,participant:b.participant,position:b.position})),attributes:x.attributes});
 const encode=x=>({relation:{id:x.id,revision:x.revision,type:x.type,context:x.context,valid:x.valid,attributes:x.attributes},bindings:x.bindings.map(b=>({owner:x.id,...b}))});
 const decode=g=>{if(!unique(g.bindings.map(b=>b.id))||g.bindings.some(b=>b.owner!==g.relation.id))throw Error("invalid role binding ownership");return {...g.relation,bindings:g.bindings.map(({owner,...b})=>b)}};
 let total=0,loss=0;for(const a of [0,1])for(const b of [0,1])for(const c of [0,1])for(const stat of ["known","unknown","absent","withheld","invalid","notApplicable"]){const x={id:"R",revision:"R:7",type:"Rel:1",context:"X:3",valid:[0,2],bindings:[{id:"b1",role:"r1",participant:"A:"+a,position:null},{id:"b2",role:"r2",participant:"B:"+b,position:0},{id:"b3",role:"r3",participant:"C:"+c,position:1}],attributes:{x:{status:stat,...(stat==="known"?{value:3}:{})}}};const g=encode(x);g.bindings.reverse();total++;if(norm(x)!==norm(decode(g)))loss++}ck("P01","N-ary identity-preserving graph projection round-trips "+total+" cases including explicit value statuses",loss,0);
 const triples=Array.from({length:8},(_,i)=>[(i>>2)&1,(i>>1)&1,i&1]);const even=triples.filter(x=>x.reduce((a,b)=>a+b,0)%2===0),odd=triples.filter(x=>x.reduce((a,b)=>a+b,0)%2===1);
 const pairs=x=>[[0,1],[0,2],[1,2]].map(([a,b])=>[...new Set(x.map(v=>v[a]+":"+v[b]))].sort());ck("P02","Pairwise projection demonstrably loses ternary correlation",JSON.stringify(pairs(even))===JSON.stringify(pairs(odd))&&JSON.stringify(even)!==JSON.stringify(odd));
 const ex={id:"R",revision:"R:7",type:"Rel:1",context:"X:3",valid:[0,2],bindings:[{id:"b",role:"r",participant:"P:1",position:null}],attributes:{}};const eg=encode(ex);eg.bindings.push(copy(eg.bindings[0]));let rejected=false;try{decode(eg)}catch{rejected=true}ck("P03","Duplicate role-binding identity rejected",rejected);
 const wrong=encode(ex);wrong.bindings[0].owner="OTHER";rejected=false;try{decode(wrong)}catch{rejected=true}ck("P04","Wrong relation ownership rejected",rejected);
 return {scope:"Finite conceptual assurance fragment only; assumptions such as integrity and warrant validity are flags, not real evidence; new supersession ordering rule is proposed; full 96-family C01–C20 interpretation and general theorem proofs remain open.",checks:results.length,passed:results.filter(x=>x.pass).length,failed:results.filter(x=>!x.pass),temporalGraphs:graphs,projectionCases:total,results,witness:w};
}
const result=run();console.log(JSON.stringify(result,null,2));if(result.failed.length)process.exitCode=1;
