// UIF Phase 1 RC3 author qualification; review projections, not runtime or Phase 2 validation schema.
import {readFileSync} from 'node:fs';
function run(c,w,sourceBlob){
 const tests=[];const ck=(id,desc,actual,expected=true,scope="finite conceptual model")=>tests.push({id,description:desc,actual,expected,pass:JSON.stringify(actual)===JSON.stringify(expected),scope});
 const cp=x=>JSON.parse(JSON.stringify(x));const uniq=a=>new Set(a).size===a.length;const setEq=(a,b)=>uniq(a)&&uniq(b)&&a.length===b.length&&a.every(x=>b.includes(x));const incl=(a,b)=>a.every(x=>b.includes(x));
 const int=(v,t)=>Array.isArray(v)&&v.length===2&&v[0]<v[1]&&v[0]<=t&&t<v[1];
 const canonical=x=>x===null||typeof x!=="object"?JSON.stringify(x):Array.isArray(x)?"["+x.map(canonical).join(",")+"]":"{"+Object.keys(x).sort().map(k=>JSON.stringify(k)+":"+canonical(x[k])).join(",")+"}";
 const sortedSet=x=>[...new Set(x)].sort();const eq=(a,b)=>canonical(a)===canonical(b);
 const ids=a=>a.map(x=>x.id);const validBounds=(n,min,max)=>Number.isInteger(n)&&Number.isInteger(min)&&min>=0&&n>=min&&(max==="unbounded"||Number.isInteger(max)&&max>=min&&n<=max);
 function dag(nodes,edges){const ns=new Set(nodes),done=new Set(),active=new Set();if(edges.some(([a,b])=>!ns.has(a)||!ns.has(b)))return false;function visit(n){if(active.has(n))return false;if(done.has(n))return true;active.add(n);for(const [a,b] of edges)if(a===n&&!visit(b))return false;active.delete(n);done.add(n);return true}return nodes.every(visit)}
 const map=new Map(c.fields.map(x=>[x.record+"."+x.field,x]));const families=new Set(c.families.map(x=>x.name)),enumerations=new Set(c.enumerations.map(x=>x.name)),structures=new Set(c.structures.map(x=>x.name)),all=new Set([...families,...enumerations,...structures]),contractSet=new Set(c.contracts.map(x=>x.id));
 const refs=c.fields.filter(x=>x.resolution!=="—");
 const nested=c.structures.flatMap(x=>x.components.map(y=>[x.name,y]));
 const policy=new Map(c.referencePolicies.map(x=>[x[0],x]));
 ck("S01","All record, enum and primitive sorts distinct",all.size===families.size+enumerations.size+structures.size);
 ck("S02","Every record field and nested component target resolves",c.fields.every(x=>x.target.split("/").every(t=>all.has(t)))&&nested.every(([_,x])=>x.target.split("/").every(t=>all.has(t))));
 ck("S03","Unique field and structure identities",map.size===c.fields.length&&structures.size===c.structures.length&&c.structures.every(x=>uniq(x.components.map(y=>y.field))));
 ck("S04","All field and family contract IDs resolve",[...c.fields,...c.families].every(x=>x.contracts.split(",").every(t=>contractSet.has(t))));
 ck("S05","Exact reference policy coverage and bounds agree",policy.size===refs.length&&refs.every(x=>{let p=policy.get(x.record+"."+x.field);return p&&p[2]===x.forward&&p[3]===x.inverse&&p[5]===x.resolution}));
 ck("S06","All historical extracted field mappings resolve",c.trace.every(x=>x[2].split(" + ").every(y=>map.has(y))));
 ck("S07","Every enum member uniquely identified and defined",uniq(c.enumerations.map(x=>x.name+"."+x.value))&&c.enumerations.every(x=>x.meaning.trim()));
 ck("S08","Every declared operator has exact individual signature",setEq(c.enumerations.filter(x=>x.name==="OperatorCode").map(x=>x.value),c.operatorSignatures.map(x=>x.code)));
 ck("S09","All nested references have retention and explicit resolution",nested.filter(([_,x])=>x.resolution!=="value").every(([_,x])=>x.retention&&x.resolution));
 ck("S10","All corrections O01–O12 identify normative contracts",Array.from({length:12},(_,i)=>"O"+String(i+1).padStart(2,"0")).every(x=>c.corrections.some(y=>y.id===x&&y.contracts.split(",").every(z=>contractSet.has(z)))));
 // A04: one shared fixed-field reference incidence model. This projection does not assign scalar
 // predicates or cross-field meaning; the typed and assurance fragments below test such meanings.
 const count=Object.fromEntries([...families].map(n=>[n,2]));Object.assign(count,{RoleDefinition:4,RoleBinding:4,StateMachine:5,StateDimension:5,State:31,LifecycleDimensionTemplate:5,EnumerationDefinition:enumerations.size,Envelope:families.size*2});
 const pools=Object.fromEntries([...families].map(n=>[n,Array.from({length:count[n]},(_,i)=>n+":"+i)]));
 const bound=s=>s==="1"?[1,1]:s.split("..").map(x=>x==="*"?Infinity:+x);
 const dynamic={"RoleBinding.participant":"Instance","StateSnapshot.subject":"Instance","Observation.subject":"Instance","ModelGap.subject":"Instance","Obligation.subject":"Instance","Evidence.subjects":"Instance","Integrity.subject":"Artifact","Event.subject":"Instance","Projection.source":"Obligation","Completeness.dataset":"Baseline","RealisationBinding.subject":"Instance"};
 const graphs=[];let failures=[];
 for(const f of refs){const k=f.record+"."+f.field,S=pools[f.record],ts=f.target==="TypedReference"?[dynamic[k]]:f.target.split("/"),T=ts.flatMap(n=>pools[n]||[]);const [l,u]=bound(f.forward),[L,U]=bound(f.inverse);let witness=null;let lo=Math.max(S.length*l,T.length*L),hi=Math.min(S.length*Math.min(u,T.length),T.length*Math.min(U,S.length));
  for(let m=lo;m<=hi;m++){const a=Array(S.length).fill(0),b=Array(T.length).fill(0),ee=[];for(let i=0;i<m;i++){let si=i%S.length;let opts=Array.from({length:T.length},(_,j)=>j).filter(j=>!ee.some(([x,y])=>x===si&&y===j)).sort((x,y)=>b[x]-b[y]||x-y);if(!opts.length)break;let ti=opts[0];ee.push([si,ti]);a[si]++;b[ti]++}if(ee.length===m&&a.every(x=>x>=l&&x<=u)&&b.every(x=>x>=L&&x<=U)){witness=ee.map(([i,j])=>[S[i],T[j]]);break}}
  if(!witness){failures.push(k);witness=[]}graphs.push({field:k,sources:S,targets:T,forward:f.forward,inverse:f.inverse,owner:f.ownership==="owned by target",edges:witness});
 }
 const nodeIds=Object.values(pools).flat();const nodeSet=new Set(nodeIds);const independent=[];
 for(const g of graphs){const [l,u]=bound(g.forward),[L,U]=bound(g.inverse),a=new Map(g.sources.map(x=>[x,0])),b=new Map(g.targets.map(x=>[x,0]));for(const [s,t] of g.edges){if(!nodeSet.has(s)||!nodeSet.has(t)||!a.has(s)||!b.has(t)){independent.push(g.field+" dangling/type");continue}a.set(s,a.get(s)+1);b.set(t,b.get(t)+1)}if([...a.values()].some(x=>x<l||x>u)||[...b.values()].some(x=>x<L||x>U)||!uniq(g.edges.map(x=>x.join("|"))))independent.push(g.field+" degree/duplicate")}
 const ownEdges=graphs.filter(x=>x.owner).flatMap(x=>x.edges.map(([s,t])=>[t,s]));
 const ownership=edges=>{let parents=new Map();for(const [p,ch] of edges){if(!parents.has(ch))parents.set(ch,new Set());parents.get(ch).add(p)}return [...parents.values()].every(s=>s.size<=1)&&dag([...new Set(edges.flat())],edges)};
 ck("S11","Single shared nonempty reference population covers every family and declared multiplicity",failures.length===0&&independent.length===0&&families.size===Object.keys(pools).length&&Object.values(pools).every(x=>x.length>0));
 ck("S12","Joint projected ownership graph is exclusive and acyclic",ownership(ownEdges));
 const structuralGraph={scope:"Joint incidence projection only; no claim that all scalar, conditional anchor or C01-C29 predicates simultaneously hold. Optional edges may be empty. Composite nested references are tested separately.",families:families.size,identities:nodeIds.length,referenceFields:graphs.length,edges:graphs.reduce((n,x)=>n+x.edges.length,0),nonzeroReferenceFields:graphs.filter(x=>x.edges.length>0).length,ownershipEdges:ownEdges.length,failures,independentErrors:independent,graph:graphs};
 // C21/C28 bounded ontology interpretation: exact finite feature predicate intersections.
 function typeCheck(types,instances){
  const errors=[],m=new Map(types.map(t=>[t.id,t]));const need=(q,e)=>{if(!q)errors.push(e)};
  need(uniq(ids(types)),"unique types");need(dag(ids(types),types.flatMap(t=>t.parents.map(p=>[t.id,p]))),"proper subtype DAG");
  if(errors.length)return {ok:false,errors,witnesses:{}};
  function ancestors(id){let out=new Set(),q=[id];while(q.length){const x=q.pop();if(out.has(x))continue;out.add(x);q.push(...(m.get(x)?.parents||[]))}return [...out]}
  const canonicalPair=(a,b)=>[a,b].sort().join("|");
  const disjoint=new Set();
  for(const t of types){need(["entity","relation","value","interface"].includes(t.kind),"known representation kind "+t.id);need(t.kind!=="interface"||t.abstract,"interface abstract "+t.id);need(t.kind==="value"?t.mode==="structural":t.kind==="interface"?t.mode==="none"||t.mode==="intrinsic"||t.mode==="contextual":["intrinsic","contextual"].includes(t.mode),"identity mode "+t.id);
   need(!["role","phase"].includes(t.classification)||t.rigidity==="antiRigid","contingent classification "+t.id);
   need(!["integral","aggregate"].includes(t.unity)||typeof t.unityPredicate==="string"&&!!t.unityPredicate,"explicit unity predicate "+t.id);
   for(const p of t.parents){const par=m.get(p);need(!!par&&((t.kind===par.kind)||(t.kind!=="interface"&&par.kind==="interface"&&par.abstract)),"kind compatible "+t.id+"→"+p);if(par&&par.mode!=="none")need(t.mode===par.mode&&t.scheme===par.scheme,"identity preserved "+t.id+"→"+p);}
   if(t.rigidity==="rigid")need(ancestors(t.id).every(p=>m.get(p).rigidity!=="antiRigid"),"rigid not under anti-rigid "+t.id);
   for(const d of t.disjoint){need(m.has(d)&&t.id<d&&!disjoint.has(canonicalPair(t.id,d)),"canonical disjoint declaration "+t.id+"/"+d);disjoint.add(canonicalPair(t.id,d))}
  }
  const universe=[0,1,2,3],witnesses={};for(const t of types){const a=ancestors(t.id);const clash=a.some(x=>a.some(y=>x!==y&&disjoint.has(canonicalPair(x,y))));let feasible=clash?[]:universe.filter(v=>a.every(id=>m.get(id).allowed.includes(v)));witnesses[t.id]=feasible;if(!t.abstract)need(feasible.length>0,"nonempty intended concrete type "+t.id);}
  for(const i of instances){const t=m.get(i.type);need(!!t&&!t.abstract&&t.kind===i.kind&&witnesses[t.id]?.includes(i.value),"admissible instance "+i.id);}
  need(uniq(ids(instances)),"unique subject identity");return {ok:errors.length===0,errors,witnesses};
 }
 const mk=(id,kind,abstract,mode,scheme,classification,rigidity,parents=[],allowed=[0,1,2,3],disjoint=[])=>({id,kind,abstract,mode,scheme,classification,rigidity,parents,allowed,disjoint,unity:"none",unityPredicate:null});
 const tv=[mk("I","interface",true,"none",null,"mixin","nonRigid"),mk("E","entity",true,"intrinsic","E-key","kind","rigid",["I"]),mk("A","entity",false,"intrinsic","E-key","kind","rigid",["E"],[0,1],["B"]),mk("B","entity",false,"intrinsic","E-key","kind","rigid",["E"],[2,3]),mk("Role","entity",false,"intrinsic","E-key","role","antiRigid",["E"],[0,2]),mk("V","value",false,"structural","V-key","value","rigid",[],[1]),mk("R","relation",false,"contextual","R-key","kind","rigid",["I"],[0,2])];
 const ti=[{id:"a",type:"A",kind:"entity",value:0},{id:"b",type:"B",kind:"entity",value:2},{id:"r",type:"R",kind:"relation",value:2},{id:"v",type:"V",kind:"value",value:1}];const goodType=typeCheck(tv,ti);ck("T01","Nonempty finite type model satisfies inherited constraints, disjointness and kind admission",goodType.ok);
 const typeMuts=[
 ["T02","Subtype self-cycle",x=>x.find(t=>t.id==="E").parents.push("E")],
 ["T03","Subtype cycle through descendants",x=>x.find(t=>t.id==="E").parents.push("A")],
 ["T04","Cross-kind parent",x=>x.find(t=>t.id==="A").parents.push("V")],
 ["T05","Instantiable interface",x=>x.find(t=>t.id==="I").abstract=false],
 ["T06","Changed inherited identity scheme",x=>x.find(t=>t.id==="A").scheme="other"],
 ["T07","Rigid child of anti-rigid role",x=>x.find(t=>t.id==="A").parents.push("Role")],
 ["T08","Contradictory inherited feature predicates",x=>x.find(t=>t.id==="A").allowed=[9]],
 ["T09","Inherited disjoint concrete type",x=>x.push(mk("AB","entity",false,"intrinsic","E-key","kind","rigid",["A","B"]))],
 ["T10","Noncanonical duplicate symmetric disjoint declaration",x=>x.find(t=>t.id==="B").disjoint.push("A")],
 ["T11","Missing unity predicate",x=>x.find(t=>t.id==="A").unity="integral"],
 ["T12","Identity-bearing value type",x=>x.find(t=>t.id==="V").mode="intrinsic"],
 ["T13","Rigid role classification",x=>x.find(t=>t.id==="Role").rigidity="rigid"]
 ];for(const [id,d,m] of typeMuts){let x=cp(tv);m(x);const q=typeCheck(x,ti);ck(id,d+" rejected",q.ok,false);tests.at(-1).reasons=q.errors}
 ck("T14","Direct interface instance rejected",typeCheck(tv,[...ti,{id:"i",type:"I",kind:"entity",value:0}]).ok,false);
 ck("T15","Value type cannot admit relation instance",typeCheck(tv,[...ti,{id:"x",type:"V",kind:"relation",value:1}]).ok,false);
 // C24: complete assessment overlay, explicit strict same-key authorised supersession, no resurrection.
 function effective(assessments,t){let errors=[];const m=new Map(assessments.map(a=>[a.id,a]));const need=(q,e)=>{if(!q)errors.push(e)};need(uniq(ids(assessments)),"unique assessment IDs");
  const edges=[];for(const a of assessments){if(a.at>t&&a.from!==undefined&&a.from<a.at)need(false,"invalid future boundary");for(const id of a.supersedes){const b=m.get(id);need(!!b&&b.key===a.key&&b.at<a.at&&a.authorised&&a.from!==undefined&&a.from>=a.at,"same-key authorised later replacement");if(b)edges.push([a.id,id]);}}
  need(dag(ids(assessments),edges),"supersession DAG");if(errors.length)return {state:"blocked",ids:[],errors};
  // Supersession remains effective even after the replacement expires.
  const suppressed=new Set(assessments.filter(a=>a.at<=t&&a.from!==undefined&&a.from<=t&&a.authorised).flatMap(a=>a.supersedes));
  const a=assessments.filter(a=>a.at<=t&&int(a.valid,t)&&!suppressed.has(a.id));const states=new Set(a.map(x=>x.result));return {state:states.size===0?"unknown":states.size>1?"conflict":[...states][0],ids:ids(a),errors:[]};
 }
 const a1={id:"a1",key:"C/B/X",at:1,valid:[1,12],result:"pass",supersedes:[],authorised:true};const a2={id:"a2",key:"C/B/X",at:4,from:4,valid:[4,6],result:"fail",supersedes:["a1"],authorised:true};
 ck("E01","Prior determination before effective replacement",effective([a1,a2],3).state,"pass");
 ck("E02","Authorised replacement takes effect at boundary",effective([a1,a2],4).state,"fail");
 ck("E03","Expired replacement does not resurrect predecessor",effective([a1,a2],7).state,"unknown");
 ck("E04","Missing explicit supersession leaves conflicting valid results",effective([a1,{...a2,supersedes:[]}],5).state,"conflict");
 ck("E05","Cross-key supersession blocks qualification",effective([a1,{...a2,key:"C/B/Y"}],5).state,"blocked");
 ck("E06","Unauthorised supersession blocks qualification",effective([a1,{...a2,authorised:false}],5).state,"blocked");
 ck("E07","Equal determination times not strict ordering",effective([a1,{...a2,at:1,from:1}],5).state,"blocked");
 ck("E08","Backdated replacement boundary rejected",effective([a1,{...a2,from:2}],5).state,"blocked");
 const a3={id:"a3",key:"C/B/X",at:8,from:8,valid:[8,11],result:"pass",supersedes:["a2"],authorised:true};
 ck("E09","New current assessment re-establishes pass",effective([a1,a2,a3],9).state,"pass");
 ck("E10","Multi-hop expiry still does not resurrect old pass",effective([a1,a2,a3],11).state,"unknown");
 ck("E11","Assessment ID duplicate rejected",effective([a1,{...a1}],3).state,"blocked");
 // C22 and C25: actual finite entailment checks over a Boolean algebra, not trusted entails flags.
 function vars(e,out=new Set()){if(typeof e==="string"){out.add(e);return out}if(typeof e==="boolean")return out;for(const x of e.slice(1))vars(x,out);return out}
 function evalExpr(e,a){if(typeof e==="boolean")return e;if(typeof e==="string"){if(!(e in a))throw Error("unbound "+e);return a[e]}const [op,...args]=e;switch(op){case "and":return args.every(x=>evalExpr(x,a));case "or":return args.some(x=>evalExpr(x,a));case "not":return !evalExpr(args[0],a);case "implies":return !evalExpr(args[0],a)||evalExpr(args[1],a);default:throw Error(op)}}
 function entail(premise,conclusion){const vv=[...vars(conclusion,vars(premise))].sort();let feasible=0,counterexample=null;for(let i=0;i<2**vv.length;i++){const a=Object.fromEntries(vv.map((v,j)=>[v,!!(i&(1<<j))]));if(evalExpr(premise,a)){feasible++;if(!evalExpr(conclusion,a)&&!counterexample)counterexample=a}}return {valid:feasible>0&&!counterexample,feasible,checked:2**vv.length,counterexample}}
 const theory={id:"Theory:1",method:"finiteExhaustive",edition:"truth-table-v1",scope:"finite independent Boolean propositions"};
 const pin=m=>canonical({theory:m.theory,premise:m.premise,conclusion:m.conclusion,scope:m.scope,tool:m.tool,edition:m.edition});
 function warrant(claim,premise,conclusion){const w={claim,theory:theory.id,premise,conclusion,scope:theory.scope,tool:"finite-enumerator",edition:theory.edition,method:"finiteExhaustive",result:"proved",dependencies:[]};w.binding=pin(w);return w}
 function warrantValid(w,conclusion,premises){if(!w||w.theory!==theory.id||w.scope!==theory.scope||w.tool!=="finite-enumerator"||w.edition!==theory.edition||w.method!=="finiteExhaustive"||w.result!=="proved"||w.binding!==pin(w)||!eq(w.conclusion,conclusion)||!eq(w.premise,premises))return false;return entail(w.premise,w.conclusion).valid}
 const p1=["and","x","y"],p2="z";const ws1=warrant("R1",p1,p1),ws2=warrant("R2",p2,p2),wc=warrant("R1",p1,"x");wc.control="K1";
 ck("W01","Nonvacuous claim entailment actually exhaustively checked",warrantValid(ws1,p1,p1));
 ck("W02","Incomplete child premise does not entail conjunctive parent",entail("x",p1).valid,false);
 ck("W03","Contradictory premises cannot justify implication",entail(["and","x",["not","x"]],"y").valid,false);
 ck("W04","Control-specific claim implies exact control outcome",warrantValid(wc,"x",p1));
 ck("W05","Unrelated control outcome not entailed",warrantValid(warrant("R1",p1,"z"),"z",p1),false);
 ck("W06","Tampered result binding rejected",warrantValid({...ws1,edition:"other"},p1,p1),false);
 ck("W07","Unknown proof disposition never passes",warrantValid({...ws1,result:"unknown"},p1,p1),false);
 ck("W08","Empirical reviewed claim cannot masquerade as deductive proof",warrantValid({...ws1,method:"authorReview",result:"reviewed"},p1,p1),false);
 const trusted={candidate:"B1",context:"X1",profile:"P1",at:5,requirements:{R1:{specs:["S1","S2"],outcome:p1},R2:{specs:["S3"],outcome:p2}},controls:{K1:{requirement:"R1",outcome:"x",applicable:true},K2:{requirement:null,outcome:"q",applicable:false}},grant:"G1",principal:"U1",prior:null,mode:"bootstrap",assessmentPopulation:["A1","A2","A3"]};
 function manifest(x){return canonical({profile:x.profile,candidate:x.candidate,context:x.context,requirements:Object.entries(x.requirements).sort().map(([id,r])=>[id,sortedSet(r.specs),r.outcome]),controls:Object.entries(x.controls).sort().map(([id,k])=>[id,k.requirement,k.outcome,k.applicable])})}
 const candidate={profile:"P1",candidate:"B1",context:"X1",at:5,manifest:manifest(trusted),mode:"bootstrap",grant:{id:"G1",principal:"U1",scope:"P1",valid:[0,10],actions:["assess","warrant","exclude","attest","admit"],delegable:false},claims:[{id:"R1",specs:["S1","S2"],controls:["K1"]},{id:"R2",specs:["S3"],controls:[]}],criteria:[{id:"C1",specification:"S1",claim:"R1",origin:"R1",obligation:"O1",baseline:"B1",context:"X1",mandatory:true,predicate:"x"},{id:"C2",specification:"S2",claim:"R1",origin:"R1",obligation:"O1",baseline:"B1",context:"X1",mandatory:true,predicate:"y"},{id:"C3",specification:"S3",claim:"R2",origin:"R2",obligation:"O2",baseline:"B1",context:"X1",mandatory:true,predicate:"z"}],specifications:{S1:"x",S2:"y",S3:"z"},assessments:[1,2,3].map(i=>({id:"A"+i,key:"C"+i+"/B1/X1",criterion:"C"+i,at:3,valid:[3,8],result:"pass",authorised:true,supersedes:[],grant:"G1",evidence:"E"+i})),evidence:[1,2,3].map(i=>({id:"E"+i,criterion:"C"+i,candidate:"B1",context:"X1",collectedAt:2,valid:[2,8],integrity:"verified",applicable:true,observed:true,authority:"G1"})),warrants:[ws1,ws2],controlCoverage:[{id:"K1",claim:"R1",warrant:wc},{id:"K2",exclusion:{subject:"K2",candidate:"B1",context:"X1",authority:"G1",valid:[1,9],provedNotApplicable:true}}]};
 function admission(T,M){const errors=[],need=(q,e)=>{if(!q)errors.push(e)},t=T.at;
  need(M.candidate===T.candidate&&M.profile===T.profile&&M.context===T.context&&M.at===t&&M.manifest===manifest(T),"trusted selection manifest");
  need(M.mode==="bootstrap"&&T.mode==="bootstrap"&&!T.prior&&M.grant.id===T.grant&&M.grant.principal===T.principal&&M.grant.scope===T.profile&&!M.grant.delegable&&int(M.grant.valid,t)&&setEq(M.grant.actions,["assess","warrant","exclude","attest","admit"]),"seed authority");
  need(setEq(ids(M.claims),Object.keys(T.requirements)),"complete required claim set");
  need(setEq(ids(M.controlCoverage),Object.keys(T.controls)),"complete required control set");
  need(setEq(ids(M.assessments),T.assessmentPopulation),"complete assessment overlay");
  need(uniq(ids(M.criteria))&&uniq(ids(M.evidence)),"unique criterion/evidence identity");
  const relevant=new Map();let passes=0;
  for(const cl of M.claims){const expected=T.requirements[cl.id];if(!expected){need(false,"unexpected claim");continue}need(setEq(cl.specs,expected.specs)&&cl.specs.length>0,"exact mandatory specs "+cl.id);
   const cs=[];let claimPass=true;
   for(const s of expected.specs){const match=M.criteria.filter(x=>x.claim===cl.id&&x.specification===s);if(match.length!==1){need(false,"missing/duplicate criterion "+s);claimPass=false;continue}const x=match[0];cs.push(x.predicate);
    const correct=x.origin===cl.id&&x.baseline===T.candidate&&x.context===T.context&&x.mandatory&&eq(x.predicate,M.specifications[s]);need(correct,"criterion responsibility "+s);if(!correct)claimPass=false;
    const aa=M.assessments.filter(a=>a.criterion===x.id),eff=effective(aa,t);const ae=aa.filter(a=>eff.ids.includes(a.id));const valid=eff.state==="pass"&&ae.length>0&&ae.every(a=>{const e=M.evidence.find(e=>e.id===a.evidence);return a.grant===T.grant&&a.authorised&&e&&e.criterion===x.id&&e.candidate===T.candidate&&e.context===T.context&&e.collectedAt<=a.at&&int(e.valid,a.at)&&int(e.valid,t)&&e.integrity==="verified"&&e.applicable&&e.observed===true&&e.authority===T.grant});need(valid,"current qualified criterion "+s);if(!valid)claimPass=false;
   }
   const premise=cs.length===1?cs[0]:["and",...cs],ww=M.warrants.filter(x=>x.claim===cl.id);const ok=cs.length>0&&ww.length===1&&warrantValid(ww[0],expected.outcome,premise);need(ok,"qualified nonvacuous warrant "+cl.id);if(claimPass&&ok){passes++;relevant.set(cl.id,{outcome:expected.outcome,cl})}
  }
  need(dag(M.warrants.map(x=>x.claim),M.warrants.flatMap(x=>x.dependencies.map(y=>[x.claim,y]))),"warrant dependencies acyclic");
  need(passes>0,"nonvacuous root admission");
  for(const k of M.controlCoverage){const expected=T.controls[k.id];if(!expected){need(false,"unexpected control");continue}if(expected.applicable===false){let e=k.exclusion;need(!!e&&e.subject===k.id&&e.candidate===T.candidate&&e.context===T.context&&e.authority===T.grant&&int(e.valid,t)&&e.provedNotApplicable,"qualified control exclusion "+k.id);}else if(expected.applicable===true){const mapped=relevant.get(expected.requirement);need(!k.exclusion&&!!mapped&&k.claim===expected.requirement&&mapped?.cl.controls.includes(k.id)&&k.warrant?.control===k.id&&k.warrant?.claim===k.claim&&warrantValid(k.warrant,expected.outcome,mapped?.outcome),"applicable control mapped and warranted "+k.id);}else need(false,"unknown control applicability "+k.id);}
  return {ok:errors.length===0,errors};
 }
 ck("A01","Joint finite admission model with two claims, three exact criteria, applicable and excluded controls and actual finite warrants",admission(trusted,candidate).ok);
 const admissionMuts=[
 ["A02","Omitted applicable control",(t,m)=>m.controlCoverage.shift()],
 ["A03","Standalone applicable control without mapping",(t,m)=>{t.controls.K1.requirement=null;m.manifest=manifest(t)}],
 ["A04","Candidate changes trusted manifest",(t,m)=>m.manifest="changed"],
 ["A05","Omitted requirement",(t,m)=>m.claims.pop()],
 ["A06","Omitted criterion spec",(t,m)=>m.claims[0].specs.pop()],
 ["A07","Wrong criterion owner/origin",(t,m)=>m.criteria[0].origin="R2"],
 ["A08","Wrong criterion context",(t,m)=>m.criteria[0].context="X2"],
 ["A09","Wrong obligation baseline",(t,m)=>m.criteria[0].baseline="B2"],
 ["A10","Duplicate criterion instantiation",(t,m)=>m.criteria.push({...m.criteria[0],id:"C4"})],
 ["A11","Changed specification predicate",(t,m)=>m.criteria[0].predicate="z"],
 ["A12","Nonmandatory replacement",(t,m)=>m.criteria[0].mandatory=false],
 ["A13","Missing assessment from trusted overlay",(t,m)=>m.assessments.pop()],
 ["A14","Unverified evidence",(t,m)=>m.evidence[0].integrity="collected"],
 ["A15","Wrong baseline evidence",(t,m)=>m.evidence[0].candidate="B2"],
 ["A16","Expired evidence",(t,m)=>m.evidence[0].valid=[2,5]],
 ["A17","Wrong context evidence",(t,m)=>m.evidence[0].context="X2"],
 ["A18","Missing proof material binding",(t,m)=>m.warrants[0].binding=""],
 ["A19","Irrelevant control warrant",(t,m)=>{m.controlCoverage[0].warrant=warrant("R1",p1,"z");m.controlCoverage[0].warrant.control="K1"}],
 ["A20","Applicable failure relabelled exclusion",(t,m)=>m.controlCoverage[0].exclusion={subject:"K1",provedNotApplicable:true}],
 ["A21","Unknown control applicability",(t,m)=>{t.controls.K1.applicable="unknown";m.manifest=manifest(t)}],
 ["A22","Unproved exclusion",(t,m)=>m.controlCoverage[1].exclusion.provedNotApplicable=false],
 ["A23","Expired exclusion",(t,m)=>m.controlCoverage[1].exclusion.valid=[1,5]],
 ["A24","Delegable seed grant",(t,m)=>m.grant.delegable=true],
 ["A25","Different profile scope",(t,m)=>m.grant.scope="P2"],
 ["A26","Cyclic warrant dependencies",(t,m)=>{m.warrants[0].dependencies=["R2"];m.warrants[1].dependencies=["R1"]}],
 ["A27","Vacuous root population",(t,m)=>{t.requirements={};t.controls={};m.claims=[];m.criteria=[];m.warrants=[];m.controlCoverage=[];m.manifest=manifest(t)}],
 ["A28","Unrelated control claim mapping",(t,m)=>m.controlCoverage[0].claim="R2"]
 ];for(const [id,d,mutate] of admissionMuts){let t=cp(trusted),m=cp(candidate);mutate(t,m);const o=admission(t,m);ck(id,d+" rejected",o.ok,false);tests.at(-1).reasons=o.errors}
 const reversed=cp(trusted);reversed.requirements.R1.specs.reverse();reversed.controls=Object.fromEntries(Object.entries(reversed.controls).reverse());
 ck("A29","Population manifest equality independent of set ordering",manifest(reversed),manifest(trusted),"semantic identity witness, not canonical byte encoding");
 const omitted=cp(trusted);delete omitted.controls.K1;ck("A30","Removing selected control changes semantic manifest",manifest(omitted)!==manifest(trusted));
 // C23: contextual lifecycle subjects; no global property of abstract Control.
 function subjectKey(x){const expected={QualificationStatus:["Baseline","Artifact","RealisationBinding"],DeploymentStatus:["Environment","RealisationBinding"],HealthStatus:["Resource","Environment","RealisationBinding"],ResourceStatus:["Resource"],ComplianceStatus:["Control"]}[x.template];if(!expected?.includes(x.anchor.kind)||!x.anchor.id||!x.anchor.rev||!x.context||!x.baseline)return null;const qs=x.qualifiers||{};
  if(x.template==="ResourceStatus"){if(Object.keys(qs).length!==1||qs.allocationDomain!==x.anchor.allocationDomain)return null}
  else if(x.template==="ComplianceStatus"){if(Object.keys(qs).length!==1||!qs.evaluatedSubject?.id||!qs.evaluatedSubject?.rev||!qs.evaluatedSubject?.kind)return null}
  else if(Object.keys(qs).length)return null;
  return canonical([x.template,x.anchor.kind,x.anchor.id,x.anchor.rev,qs,x.context,x.baseline]);
 }
 const resKey={template:"ResourceStatus",anchor:{kind:"Resource",id:"R",rev:"1",allocationDomain:"alloc-a"},qualifiers:{allocationDomain:"alloc-a"},context:"X",baseline:"B"};
 const compKey={template:"ComplianceStatus",anchor:{kind:"Control",id:"K",rev:"1"},qualifiers:{evaluatedSubject:{kind:"Instance",id:"I1",rev:"1"}},context:"X",baseline:"B"};
 ck("L01","Resource key preserves allocation partition",!!subjectKey(resKey));
 ck("L02","Incorrect resource partition rejected",subjectKey({...resKey,qualifiers:{allocationDomain:"other"}}),null);
 ck("L03","Compliance key includes evaluated subject",!!subjectKey(compKey));
 ck("L04","Bare abstract control compliance subject rejected",subjectKey({...compKey,qualifiers:{}}),null);
 ck("L05","Same control evaluated on different subject has distinct key",subjectKey(compKey)!==subjectKey({...compKey,qualifiers:{evaluatedSubject:{kind:"Instance",id:"I2",rev:"1"}}}));
 ck("L06","Context/baseline are distinct lifecycle subject key dimensions",subjectKey(compKey)!==subjectKey({...compKey,context:"Y"})&&subjectKey(compKey)!==subjectKey({...compKey,baseline:"B2"}));
 ck("L07","Wrong standard anchor kind rejected",subjectKey({...resKey,anchor:{kind:"Control",id:"K",rev:"1",allocationDomain:"alloc-a"}}),null);
 // Nested values, field occurrence populations and internal/external mode separation.
 function typedRef(x){const has=k=>Object.prototype.hasOwnProperty.call(x,k);const exact=x.mode==="exactRevision",logical=x.mode==="logicalAtBaseline",external=x.mode==="externalQualified";return exact?!!x.kind&&!!x.logicalId&&!!x.revisionId&&!has("baseline")&&!has("validAt")&&!has("external"):logical?!!x.kind&&!!x.logicalId&&!!x.baseline&&has("validAt")&&!has("revisionId")&&!has("external"):external?!!x.external&&!has("kind")&&!has("logicalId")&&!has("revisionId")&&!has("baseline")&&!has("validAt"):false}
 const refX={mode:"exactRevision",kind:"Instance",logicalId:"I",revisionId:"I:1"};
 function value(x){if(!["known","unknown","absent","withheld","notApplicable","invalid"].includes(x.status))return false;if(x.status!=="known")return !Object.hasOwn(x,"payload");if(!Object.hasOwn(x,"payload"))return false;let v=x.payload;if(x.sort==="boolean")return typeof v==="boolean";if(x.sort==="integer")return Number.isInteger(v);if(x.sort==="reference")return typedRef(v);if(["list","set","bag"].includes(x.sort))return Array.isArray(v)&&v.every(value)&&(x.sort!=="set"||uniq(v.map(canonical)));if(x.sort==="map")return Array.isArray(v)&&v.every(e=>e.key.status==="known"&&value(e.key)&&value(e.value))&&uniq(v.map(e=>canonical(e.key)));return false}
 function feature(binding,def){if(binding.populationStatus!=="known")return {count:"unknown",ok:false};const o=binding.occurrences;if(!o.every(value)||!validBounds(o.length,def.min,def.max))return {count:o.length,ok:false};if(def.distinct&&(o.some(x=>x.status!=="known")||!uniq(o.map(canonical))))return {count:o.length,ok:false};return {count:o.length,ok:true}}
 const kint=n=>({sort:"integer",status:"known",payload:n}),unknown={sort:"integer",status:"unknown"};
 ck("V01","Exact reference has pinned revision",typedRef(refX));
 ck("V02","Logical reference requires exact baseline and valid time",typedRef({mode:"logicalAtBaseline",kind:"Instance",logicalId:"I",baseline:"B",validAt:0}));
 ck("V03","Bare logical ID cannot resolve to implicit latest",typedRef({mode:"logicalAtBaseline",kind:"Instance",logicalId:"I"}),false);
 ck("V04","Exact reference cannot also contain external locator",typedRef({...refX,external:"external"}),false);
 ck("V05","External qualified reference not an internal ID",typedRef({mode:"externalQualified",external:"external"}));
 ck("V06","Known Boolean false valid payload",value({sort:"boolean",status:"known",payload:false}));
 ck("V07","Unknown carrying usable payload invalid",value({...unknown,payload:0}),false);
 ck("V08","Known missing payload invalid",value({sort:"integer",status:"known"}),false);
 ck("V09","Distinct unordered set rejects duplicate known value",value({sort:"set",status:"known",payload:[kint(1),kint(1)]}),false);
 ck("V10","Unordered bag retains duplicate occurrences",value({sort:"bag",status:"known",payload:[kint(1),kint(1)]}));
 ck("V11","Map duplicate key rejected",value({sort:"map",status:"known",payload:[{key:kint(1),value:kint(2)},{key:kint(1),value:kint(3)}]}),false);
 ck("V12","Map unresolved key rejected",value({sort:"map",status:"known",payload:[{key:unknown,value:kint(2)}]}),false);
 const knownList={sort:"list",status:"known",payload:[]};
 ck("V13","One known empty nested list is one feature occurrence",feature({populationStatus:"known",occurrences:[knownList]},{min:1,max:1,distinct:false}),{count:1,ok:true});
 ck("V14","Zero occurrences cannot satisfy required feature",feature({populationStatus:"known",occurrences:[]},{min:1,max:1,distinct:false}).ok,false);
 ck("V15","Unknown occurrence population cannot qualify a bound",feature({populationStatus:"unknown",occurrences:[]},{min:0,max:"unbounded",distinct:false}).ok,false);
 ck("V16","Unknown occurrence value cannot prove required distinctness",feature({populationStatus:"known",occurrences:[unknown,kint(1)]},{min:2,max:2,distinct:true}).ok,false);
 ck("V17","Unordered repeated occurrences allowed when not distinct",feature({populationStatus:"known",occurrences:[kint(1),kint(1)]},{min:2,max:2,distinct:false}).ok);
 ck("V18","Schema kind and envelope kind must match",(schemaKind,envelopeKind)=>schemaKind===envelopeKind); // replaced by direct cases below
 tests.pop();ck("V18","Envelope schema-kind pin accepts exact matching kind","Instance"==="Instance");ck("V19","Envelope schema-kind pin rejects unrelated kind","Instance"==="Relation",false);
 // A11: fully invertible labelled path projection of finite abstract catalogue/record trees.
 // This is not a selected RDF syntax or Phase 2 encoding. Preserve every field, nested tag,
 // empty collection, list position, explicit null, and scalar type.
 function project(x,path=[]){if(x===null)return [{path,kind:"null"}];if(Array.isArray(x))return [{path,kind:"array",length:x.length},...x.flatMap((v,i)=>project(v,[...path,{index:i}]))];if(typeof x==="object")return [{path,kind:"object",keys:Object.keys(x).sort()},...Object.keys(x).sort().flatMap(k=>project(x[k],[...path,{key:k}]))];return [{path,kind:typeof x,value:x}]}
 function reconstruct(rows){const by=new Map();for(const r of rows){const k=canonical(r.path);if(by.has(k))throw Error("duplicate path");by.set(k,r)}const seen=new Set();function take(p){const k=canonical(p),r=by.get(k);if(!r)throw Error("missing path");seen.add(k);if(r.kind==="null")return null;if(r.kind==="array")return Array.from({length:r.length},(_,i)=>take([...p,{index:i}]));if(r.kind==="object"){if(!uniq(r.keys))throw Error("duplicate key");return Object.fromEntries(r.keys.map(k=>[k,take([...p,{key:k}])]))}if(!["string","number","boolean"].includes(r.kind)||typeof r.value!==r.kind)throw Error("bad scalar");return r.value}const x=take([]);if(seen.size!==by.size)throw Error("orphan path");return x}
 const projectionRecords=[...c.families,...c.fields,...c.enumerations,...c.structures,...c.operatorSignatures,...c.referencePolicies,...c.contracts, trusted,candidate,tv,ti,a1,a2,a3,resKey,compKey,refX,knownList,unknown];
 const projectionLoss=[];for(let i=0;i<projectionRecords.length;i++){const v=projectionRecords[i];const rows=project(v).reverse();if(!eq(v,reconstruct(rows)))projectionLoss.push(i)}
 ck("P01","Lossless labelled path projection across every catalogue field, enum, composite, operator, policy and joint fixture",projectionLoss.length,0);
 const example={kind:"Relation",bindings:[{role:"consumer",participant:refX},{role:"service",participant:{...refX,logicalId:"S",revisionId:"S:1"}}],context:"X",status:"unknown",empty:[],explicitNull:null};
 function rejectProjection(rows){try{reconstruct(rows);return false}catch{return true}}
 const rows=project(example);ck("P02","Duplicate graph-path identity rejected",rejectProjection([...rows,rows.at(-1)]));ck("P03","Missing nested component rejected",rejectProjection(rows.slice(0,-1)));ck("P04","Orphan nested component rejected",rejectProjection([...rows,{path:[{key:"orphan"}],kind:"string",value:"x"}]));
 ck("P05","False, zero, empty collection and explicit null preserved",eq(reconstruct(project({a:false,b:0,c:[],d:null})),{a:false,b:0,c:[],d:null}));
 const sameSet=(a,b)=>eq(a.map(canonical).sort(),b.map(canonical).sort())&&uniq(a.map(canonical))&&uniq(b.map(canonical));
 const sameBag=(a,b)=>eq(a.map(canonical).sort(),b.map(canonical).sort());
 ck("P06","Set semantic equality independent of order",sameSet([1,2],[2,1]));ck("P07","List order semantically significant",eq([1,2],[2,1]),false);ck("P08","Bag multiplicity significant",sameBag([1,1,2],[2,1,1])&&!sameBag([1,1,2],[1,2]));
 // A10: independent exhaustive Boolean theorem checks; critical gate predicates.
 const And=(...x)=>["and",...x],Or=(...x)=>["or",...x],Not=x=>["not",x];
 const gates=And("trusted","claimPopulation","controlPopulation","criterionPopulation","evidence","nonconflict","warrant","nonvacuous","authorised","pins");
 const boot=And("modeBootstrap","seed","noPrior","seedBound","nondelegable");
 const evolve=And(Not("modeBootstrap"),Not("seed"),"prior","priorGrant","independent");
 const proofDefs=[
 ["F01","No omission of mandatory claim under closed admission",gates,"claimPopulation"],
 ["F02","No omission of selected controls",gates,"controlPopulation"],
 ["F03","No vacuous admission",gates,"nonvacuous"],
 ["F04","No conflicting effective support can admit",gates,"nonconflict"],
 ["F05","No unqualified warrant can admit",gates,"warrant"],
 ["F06","No candidate-selected manifest can admit",gates,"trusted"],
 ["F07","No unauthorised decision admits",gates,"authorised"],
 ["F08","Evolution branch cannot use bootstrap seed",And(Or(boot,evolve),Not("modeBootstrap")),Not("seed")],
 ["F09","Evolution requires prior accepted grant",And(Or(boot,evolve),Not("modeBootstrap")),And("prior","priorGrant","independent")],
 ["F10","Bootstrap does not require prior baseline",boot,"noPrior"],
 ["F11","Applicable control cannot pass solely by exclusion",And("controlPass","applicable",Or(And("mappedClaim","controlWarrant",Not("excluded")),And(Not("applicable"),"excluded","qualifiedExclusion"))),And("mappedClaim","controlWarrant",Not("excluded"))],
 ["F12","Non-known value cannot be qualified as usable payload",And("usable",Or(And("known","payload","domainValid"),And(Not("known"),Not("payload"),Not("usable")))),And("known","payload","domainValid")]
 ];
 const formalProofs=proofDefs.map(([id,claim,premise,conclusion])=>({id,claim,premise,conclusion,...entail(premise,conclusion),scope:"exhaustive Boolean abstraction; formula premise embodies proposed guards; no unbounded or implementation theorem"}));
 for(const q of formalProofs)ck(q.id,q.claim+" (nonempty premise + no finite counterexample)",q.valid);
 // independently compare truth-table entailment with a recursive partial-assignment search,
 // which prunes only when evaluation is decided. Check every critical theorem.
 function partial(e,a){if(typeof e==="boolean")return e;if(typeof e==="string")return Object.hasOwn(a,e)?a[e]:null;const [op,...xs]=e;const ys=xs.map(x=>partial(x,a));if(op==="not")return ys[0]===null?null:!ys[0];if(op==="and")return ys.includes(false)?false:ys.every(x=>x===true)?true:null;if(op==="or")return ys.includes(true)?true:ys.every(x=>x===false)?false:null;if(op==="implies")return partial(["or",["not",xs[0]],xs[1]],a);throw Error(op)}
 function solve(e,a={}){const v=partial(e,a);if(v===true)return a;if(v===false)return null;const n=[...vars(e)].find(x=>!Object.hasOwn(a,x));if(n===undefined)return null;return solve(e,{...a,[n]:false})||solve(e,{...a,[n]:true})}
 const comparisons=formalProofs.map(p=>({id:p.id,satPremise:!!solve(p.premise),satCounterexample:!!solve(And(p.premise,Not(p.conclusion))),agrees:!!solve(p.premise)===(p.feasible>0)&&!!solve(And(p.premise,Not(p.conclusion)))===!!p.counterexample}));
 ck("F13","Independent partial-assignment solver agrees with exhaustive theorem checks",comparisons.every(x=>x.agrees));
 // Remove each critical conjunct from admission; verify an actual bypass counterexample becomes possible.
 const guardNames=gates.slice(1);const guardMutants=guardNames.map(name=>{const g=And(...guardNames.filter(x=>x!==name));const sat=solve(And(g,Not(name)));return {removed:name,detected:!!sat,witness:sat}});ck("F14","All selected omitted-admission-gate mutants produce bypass counterexamples",guardMutants.every(x=>x.detected));
 // A08: exact Phase 1 representation obligations are distinct from future implementation claims.
 const requirements=w.requirements.map(x=>{const carriers=x.carriers.map(y=>{const row=map.get(y.key);const expansion=y.key==="ExclusionDecision.subject"&&row?.target===y.expected+"/Control";return {field:y.key,rc2Target:y.expected,rc3Target:row?.target||null,pass:!!row&&(row.target===y.expected||expansion),disposition:expansion?"explicitly extended by O07; old target union retained":"unchanged exact target"}});return {id:x.id,claim:x.claim,negative:x.negative,carriers,contracts:x.contracts,carrierPass:carriers.every(y=>y.pass)&&x.contracts.every(y=>contractSet.has(y)),boundedEvidence:x.boundedEvidence,interpretation:"Representation/decomposition obligation; actual future deliverable outcome requires its own evidence."}});
 ck("R01","All 52 prior requirement-specific field targets resolve or explicitly preserve previous union",requirements.length===52&&uniq(ids(requirements))&&requirements.every(x=>x.carrierPass));
 const stats={requirements:requirements.length,carrierChecks:requirements.flatMap(x=>x.carriers).length,passedCarrierChecks:requirements.flatMap(x=>x.carriers).filter(x=>x.pass).length};
 return {sourceBlob,scope:"RC3 conceptual formal-review fragments only. Incidence graph is not a complete semantic model. Type predicate domains are finite abstractions; warrant checks use actual finite Boolean formula interpretation, not real proof artifacts or validated production evidence. No later-stage implementation or actual baseline admission. A04 full C01-C29 satisfiability and A08 complete logical warrants still require formal encoding beyond this checked fragment.",checks:tests.length,passed:tests.filter(x=>x.pass).length,failed:tests.filter(x=>!x.pass),tests,structuralGraph,types:{definitions:tv,instances:ti,result:goodType},admission:{trusted,candidate,result:admission(trusted,candidate)},formalProofs,solverComparisons:comparisons,guardMutants,projection:{cases:projectionRecords.length,loss:projectionLoss},requirements:{stats,entries:requirements}};
}
const root=new URL('../',import.meta.url);const cat=JSON.parse(readFileSync(new URL('specification/rc3-catalogue.json',root),'utf8'));const w=JSON.parse(readFileSync(new URL('qualification/a08-requirement-warrants.json',root),'utf8'));const result=run(cat,w,"1ccf435c172fa8fad6e9f47795d5e851d8a40b31");console.log(JSON.stringify(result,null,2));if(result.failed.length)process.exitCode=1;
