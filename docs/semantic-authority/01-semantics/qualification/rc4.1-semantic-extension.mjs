// RC4.1 bounded semantic extension; Node 18+.
import {readFileSync} from 'node:fs';
function qualify(c){
 const cp=x=>JSON.parse(JSON.stringify(x)),eq=(a,b)=>JSON.stringify(a)===JSON.stringify(b),unique=a=>new Set(a).size===a.length,same=(a,b)=>unique(a)&&unique(b)&&eq([...a].sort(),[...b].sort()),bad=reason=>({ok:false,reason});
 const enumOf=n=>c.enumerations.filter(x=>x.name===n).map(x=>x.value),reps=enumOf("FeatureRepresentation"),kinds=enumOf("RuleDependencyKind");
 if(!same(reps,["scalar","list","set","bag"])||!same(kinds,["monotone","nonMonotone","absence"]))throw Error("unexpected vocabulary");
 const tests=[];function test(id,desc,actual,expected,cases=1){tests.push({id,desc,actual,expected,cases,pass:eq(actual,expected)})}
 function feature(m){
  const by=new Map(m.decls.map(d=>[d.id,d])),types=new Map(m.types.map(t=>[t.id,t]));if(by.size!==m.decls.length||types.size!==m.types.length||!types.has(m.subject))return bad("identity");
  function anc(t,path=[]){if(path.includes(t)||!types.has(t))throw Error("ancestry");return new Set([t,...types.get(t).parents.flatMap(p=>[...anc(p,[...path,t])])])}
  let scope;try{scope=anc(m.subject);for(const t of types.keys())anc(t)}catch{return bad("ancestry")}
  const key=d=>d.origin??d.id;
  for(const d of m.decls){
   if(!types.has(d.owner)||!reps.includes(d.rep)||!Number.isInteger(d.min)||!Number.isInteger(d.max)||d.min<0||d.max<d.min||!unique(d.domain)||d.domain.some(x=>!Number.isInteger(x))||!unique(d.refines)||typeof d.distinct!=="boolean")return bad("declaration");
   if(d.rep==="scalar"&&d.max>1||d.ordered!==(d.rep==="list")||d.rep==="set"&&!d.distinct||d.rep==="bag"&&d.distinct||d.occurrenceDomain!==d.rep+":integer")return bad("representation");
   if(d.origin===null){if(d.refines.length)return bad("root refines");continue}
   const r=by.get(d.origin);if(!r||r.origin!==null||r.id===d.id||!d.refines.length||r.rep!==d.rep||r.occurrenceDomain!==d.occurrenceDomain||d.owner===r.owner||!anc(d.owner).has(r.owner))return bad("origin");
   for(const id of d.refines){const p=by.get(id);if(!p||key(p)!==r.id||p.owner===d.owner||!anc(d.owner).has(p.owner)||p.distinct&&!d.distinct)return bad("refines")}
  }
  const active=m.decls.filter(d=>scope.has(d.owner));if(active.some(d=>typeof d.applicable!=="boolean"))return bad("applicability");
  const groups=new Map();for(const d of active.filter(d=>d.applicable)){const k=key(d);groups.set(k,[...(groups.get(k)||[]),d])}
  if(!same(m.bindings.map(b=>b.root),[...groups.keys()]))return bad("binding population");
  const values={};for(const b of m.bindings){const ds=groups.get(b.root),r=by.get(b.root),min=Math.max(...ds.map(d=>d.min)),max=Math.min(...ds.map(d=>d.max)),domain=ds.map(d=>d.domain).reduce((a,b)=>a.filter(x=>b.includes(x))),distinct=ds.some(d=>d.distinct);
   if(min>max||min>0&&!domain.length||distinct&&min>domain.length)return bad("infeasible intersection");
   if(b.population!=="known")return bad("unresolved population");
   if(!Array.isArray(b.items)||b.items.length<min||b.items.length>max||b.items.some(x=>!domain.includes(x))||distinct&&!unique(b.items))return bad("occurrences");
   values[b.root]=r.rep==="scalar"?(b.items.length?{status:"known",value:b.items[0]}:{status:"absent"}):{status:"known",kind:r.rep,items:r.rep==="list"?b.items:[...b.items].sort((a,b)=>a-b)};
  }return {ok:true,values};
 }
 function view(j,v){
  if(v.journal!==j.id||!Number.isInteger(v.watermark)||v.watermark<0||v.watermark>j.entries.length||!Number.isInteger(v.knownAt)||!Number.isInteger(v.validAt))return bad("view");
  if(!unique(j.entries.map(r=>r.revision))||j.entries.some((r,i)=>r.journal!==j.id||r.sequence!==i+1||!Number.isInteger(r.recordedAt)))return bad("journal sequence");
  const visible=j.entries.filter(r=>r.sequence<=v.watermark&&r.recordedAt<=v.knownAt).map(r=>r.revision);
  return same(v.members,visible)?{ok:true,visible:[...visible].sort()}:bad("manifest mismatch");
 }
 const D=[0,1,2,3],le=(a,b)=>(a&b)===a;
 function ev(e,s){if(e.op==="read")return s[e.p];if(e.op==="const")return e.value;if(e.op==="positive")return ev(e.arg,s)&1;if(e.op==="negativeSupport")return ev(e.arg,s)&2?1:0;if(e.op==="qualifies")return ev(e.arg,s)===1?1:0;if(e.op==="absentPositive")return ev(e.arg,s)&1?0:1;if(e.op==="and")return e.args.every(x=>ev(x,s)&1)?1:0;if(e.op==="or")return e.args.some(x=>ev(x,s)&1)?1:0;throw Error("operator")}
 function reads(e){if(e.op==="read")return [e.p];if(e.op==="const")return [];if(e.arg)return reads(e.arg);if(e.args)return e.args.flatMap(reads);throw Error("expression")}
 function absence(e){if(e.op==="absentPositive")return reads(e.arg);if(e.arg)return absence(e.arg);if(e.args)return e.args.flatMap(absence);return []}
 const assignments=ps=>ps.reduce((xs,p)=>xs.flatMap(s=>D.map(v=>({...s,[p]:v}))),[{}]);
 function mono(e,p){let count=0;for(const s of assignments([...new Set(reads(e))]))for(const v of D)if(le(s[p],v)){count++;const t={...s,[p]:v};if(!le(ev(e,s),ev(e,t)))return {ok:false,before:s,after:t,outputs:[ev(e,s),ev(e,t)],count}}return {ok:true,count}}
 function infer(m){
  const ps=Object.keys(m.strata);if(!same(Object.keys(m.initial),ps)||Object.values(m.initial).some(v=>!D.includes(v))||ps.some(p=>!Number.isInteger(m.strata[p])||m.strata[p]<0)||!Number.isInteger(m.budget)||m.budget<0)return bad("domain");
  for(const r of m.rules){
   if(!ps.includes(r.head)||![1,2].includes(r.bit))return bad("head");
   let rp,ap;try{rp=[...new Set(reads(r.expr))];ap=[...new Set(absence(r.expr))];if(assignments(rp).some(s=>!D.includes(ev(r.expr,s))))return bad("expression range")}catch{return bad("expression")}
   if(!same(r.dependencies.map(d=>d.p),rp)||rp.some(p=>!ps.includes(p)))return bad("dependency inventory");
   for(const d of r.dependencies){
    if(!kinds.includes(d.kind)||d.negative!==(d.kind==="absence")||ap.includes(d.p)!==(d.kind==="absence"))return bad("classification");
    if(d.kind==="monotone"&&!mono(r.expr,d.p).ok)return bad("monotonicity");
    if(d.kind==="absence"&&!m.complete.includes(d.p))return bad("absence completeness");
    if(d.kind==="monotone"?m.strata[r.head]<m.strata[d.p]:m.strata[r.head]<=m.strata[d.p])return bad("stratification");
   }
  }
  const s={...m.initial};let added=0;
  for(const str of [...new Set(Object.values(m.strata))].sort((a,b)=>a-b)){let change=true;while(change){change=false;for(const r of m.rules.filter(r=>m.strata[r.head]===str))if((ev(r.expr,s)&1)&&!(s[r.head]&r.bit)){if(added>=m.budget)return bad("budget incomplete");s[r.head]|=r.bit;added++;change=true}}}
  return {ok:true,s,added};
 }
 const root={id:"f0",owner:"Base",origin:null,refines:[],rep:"list",ordered:true,distinct:false,min:0,max:3,domain:[1,2],occurrenceDomain:"list:integer",applicable:true},child={...root,id:"f1",owner:"Child",origin:"f0",refines:["f0"],max:1,domain:[2]};
 const f={types:[{id:"Base",parents:[]},{id:"Child",parents:["Base"]}],decls:[root,child],subject:"Child",bindings:[{root:"f0",population:"known",items:[2]}]};
 const j={id:"J",entries:[{journal:"J",sequence:1,recordedAt:5,revision:"f0"},{journal:"J",sequence:2,recordedAt:5,revision:"f1"},{journal:"J",sequence:3,recordedAt:7,revision:"f2"}]},v={journal:"J",watermark:1,knownAt:5,validAt:5,members:["f0"]};
 const expr=op=>({op,arg:{op:"read",p:"p"}}),q=expr("qualifies"),pos=expr("positive"),neg=expr("negativeSupport"),abs=expr("absentPositive"),dep=(p,kind)=>({p,kind,negative:kind==="absence"});
 const i={strata:{p:0,q:1,r:1},initial:{p:1,q:0,r:0},complete:["p"],budget:6,rules:[{head:"q",bit:1,expr:q,dependencies:[dep("p","nonMonotone")]},{head:"r",bit:1,expr:{op:"positive",arg:{op:"read",p:"q"}},dependencies:[dep("q","monotone")]}]};
 test("F01","C41 stable list access after narrowing",feature(f),{ok:true,values:{f0:{status:"known",kind:"list",items:[2]}}});
 let fc=0,fb=[];for(const rep of reps)for(let max=0;max<=3;max++)for(let n=0;n<=3;n++){if(rep==="scalar"&&max>1)continue;const m=cp(f);for(const d of m.decls)Object.assign(d,{rep,ordered:rep==="list",distinct:rep==="set",occurrenceDomain:rep+":integer",domain:[1,2,3],max:rep==="scalar"?1:3});m.decls[1].max=max;m.bindings[0].items=[1,2,3].slice(0,n);const a=feature(m);fc++;if(a.ok!==(n<=max)||a.ok&&(rep==="scalar"?a.values.f0.status!==(n?"known":"absent"):a.values.f0.kind!==rep))fb.push({rep,max,n,a})}test("F02","Representation/bounds/count grid",fb,[],fc);
 const fm=[["changed representation",m=>m.decls[1].rep="scalar"],["duplicate binding",m=>m.bindings.push(cp(m.bindings[0]))],["empty required domain intersection",m=>{m.decls[1].min=1;m.decls[1].domain=[3]}],["wrong origin",m=>m.decls[1].origin="missing"],["unknown applicability",m=>m.decls[1].applicable="unknown"],["unknown population",m=>m.bindings[0].population="unknown"],["wrong value domain",m=>m.bindings[0].items=[1]],["cyclic inheritance",m=>m.types[0].parents=["Child"]]];
 fm.forEach(([name,mut],k)=>{let m=cp(f);mut(m);test("F"+(k+3),name,feature(m).ok,false)});
 test("V01","C44 equal timestamp watermark",view(j,v),{ok:true,visible:["f0"]});
 let vc=0,vb=[];for(let w=0;w<=3;w++)for(let t=4;t<=8;t++)for(let mask=0;mask<8;mask++){const members=j.entries.filter((_,k)=>mask&(1<<k)).map(r=>r.revision),expect=mask===(w>=1&&t>=5?1:0)+(w>=2&&t>=5?2:0)+(w>=3&&t>=7?4:0),actual=view(j,{...v,watermark:w,knownAt:t,members}).ok;vc++;if(actual!==expect)vb.push({w,t,mask})}test("V02","All cutoff and candidate manifest combinations",vb,[],vc);
 const vm=[["duplicate sequence",(j,v)=>j.entries[1].sequence=1],["foreign journal",(j,v)=>j.entries[1].journal="Other"],["duplicate revision",(j,v)=>j.entries[1].revision="f0"],["uncommitted watermark",(j,v)=>v.watermark=4],["omission",(j,v)=>v.members=[]],["invisible addition",(j,v)=>v.members.push("f1")],["duplicate member",(j,v)=>v.members.push("f0")]];
 vm.forEach(([name,mut],k)=>{let jj=cp(j),vv=cp(v);mut(jj,vv);test("V"+(k+3),name,view(jj,vv).ok,false)});
 let si=cp(i);si.strata.q=0;test("I01","C48 same-stratum nonmonotone rejection",infer(si).ok,false);
 test("I02","qualifies nonmonotone",mono(q,"p").ok,false);test("I03","positive/explicit negative monotone",[mono(pos,"p").ok,mono(neg,"p").ok],[true,true],18);test("I04","absence nonmonotone",mono(abs,"p").ok,false);test("I05","Stratified witness",infer(i),{ok:true,s:{p:1,q:1,r:1},added:2});
 let ic=0,ib=[];for(const h of [0,1,2])for(const b of [0,1,2])for(const kind of kinds)for(const complete of [false,true]){const m={strata:{p:b,q:h},initial:{p:1,q:0},complete:complete?["p"]:[],budget:4,rules:[{head:"q",bit:1,expr:kind==="monotone"?pos:kind==="nonMonotone"?q:abs,dependencies:[dep("p",kind)]}]},expect=kind==="monotone"?h>=b:h>b&&(kind!=="absence"||complete);ic++;if(infer(m).ok!==expect)ib.push({h,b,kind,complete})}test("I06","All stratum/kind/completeness combinations",ib,[],ic);
 const im=[["false monotone",m=>m.rules[0].dependencies=[dep("p","monotone")]],["missing read",m=>m.rules[0].dependencies=[]],["negative flag mismatch",m=>m.rules[0].dependencies[0].negative=true],["budget incomplete",m=>m.budget=1],["nonmonotone cycle",m=>m.rules.push({head:"p",bit:1,expr:{op:"positive",arg:{op:"read",p:"r"}},dependencies:[dep("r","monotone")]})],["absence incomplete",m=>{m.rules[0].expr=abs;m.rules[0].dependencies=[dep("p","absence")];m.complete=[]}]];
 im.forEach(([name,mut],k)=>{let m=cp(i);mut(m);test("I"+(k+7),name,infer(m).ok,false)});
 const joint={feature:cp(f),view:{...v,watermark:2,members:["f0","f1"]},inference:cp(i)};
 // Independent scenario pins are not derived from the candidate under test.
 const target={journal:"J",watermark:2,knownAt:5,validAt:5,subject:"Child",expectedRoot:"f0",expectedItems:[2]};
 function check(m){
  const vv=view(j,m.view);if(!vv.ok)return bad("view:"+vv.reason);
  if(!same(m.feature.decls.map(d=>d.id),vv.visible))return bad("declaration population");
  // This bounded model treats the journal's feature revisions as immutable, with payloads externally fixed.
  const revisions={f0:root,f1:child};if(m.feature.decls.some(d=>!eq(d,revisions[d.id])))return bad("immutable revision payload");
  const ff=feature(m.feature);if(!ff.ok)return bad("feature:"+ff.reason);
  if(m.inference.initial.p!==(ff.values.f0?.items?.includes(2)?1:0))return bad("inference input");
  const ii=infer(m.inference);if(!ii.ok)return bad("inference:"+ii.reason);return {ok:true,visible:vv.visible,value:ff.values.f0,support:ii.s};
 }
 function admit(m,t){const r=check(m);if(!r.ok)return r;for(const k of ["journal","watermark","knownAt","validAt"])if(m.view[k]!==t[k])return bad("target view mismatch");if(m.feature.subject!==t.subject||!eq(m.feature.bindings.find(b=>b.root===t.expectedRoot)?.items,t.expectedItems))return bad("target input mismatch");return r}
 const expected={ok:true,visible:["f0","f1"],value:{status:"known",kind:"list",items:[2]},support:{p:1,q:1,r:1}};
 test("J01","Pinned joint witness",admit(joint,target),expected);
 const jm=[["old watermark",m=>m.view.watermark=1],["manifest omission",m=>m.view.members.pop()],["representation change",m=>m.feature.decls[1].rep="scalar"],["declaration omission",m=>m.feature.decls.pop()],["wrong feature value",m=>m.feature.bindings[0].items=[1]],["wrong inference input",m=>m.inference.initial.p=0],["same stratum",m=>m.inference.strata.q=0],["false monotone",m=>m.inference.rules[0].dependencies[0].kind="monotone"],["zero budget",m=>m.inference.budget=0]];
 let valid=[],admitted=[],failures=[];const outcomes=[];
 for(let mask=0;mask<2**jm.length;mask++){let m=cp(joint);jm.forEach(([_,mut],k)=>{if(mask&(1<<k))mut(m)});const r=check(m),p=admit(m,target);if(r.ok)valid.push(mask);if(p.ok)admitted.push(mask);if(mask&&!(mask&(mask-1))&&r.ok)failures.push(mask);outcomes.push({mask,consistent:r.ok,admitted:p.ok,reason:p.ok?null:p.reason})}
 test("J02","All single mutations rejected on consistency",failures,[],9);
 test("J03","All combined masks evaluated; alternate valid histories retained",valid,[0,11,15,59,63,315,319],512);
 test("J04","Only original scenario admitted under independent target",admitted,[0],512);
 let alt=cp(joint);alt.view=cp(v);alt.feature.decls.pop();test("J05","Historical view admissible for its own independent target",admit(alt,{...target,watermark:1}).ok,true);
 let wrong=cp(joint);wrong.feature.decls[1].domain=[1,2];test("J06","Payload change under same revision identity rejected",check(wrong).ok,false);
 const stats={checks:tests.length,passed:tests.filter(t=>t.pass).length,failed:tests.filter(t=>!t.pass).map(t=>t.id),countedCases:tests.reduce((n,t)=>n+t.cases,0),jointAssignments:512,consistentAssignments:valid.length,admittedAssignments:admitted.length};
 return {scope:"Finite C41/C44/C48 regression and linked semantic fragment; integer features, explicit type ancestry, independently supplied complete journal with contiguous sequences (stronger profile), integer timestamps, finite propositional support expressions. No cryptographic digest, actual journal attestation, arbitrary typed-value equality, quantified inference, full C50 supersession or complete C01–C50 theory. Absence completeness externally assumed. Fixed scenario inputs are independent fixtures, not evidence of external operational truth. Conditional author derivations only.",stats,tests,witness:{journal:j,immutableFeaturePayloads:{f0:root,f1:child},target,model:joint,result:admit(joint,target)},outcomes,monotonicityCounterexamples:{qualifies:mono(q,"p"),absence:mono(abs,"p")},derivations:["C41: root representation determines access; checked refinements preserve root representation independent of effective cardinality.","C44: visible iff both cutoff inequalities hold, so equal timestamps cannot circumvent watermark. Exact membership equality forbids additions and omissions relative to trusted complete finite input.","C48: coordinatewise monotonicity yields product monotonicity; support union is inflationary; at most 2n strict additions on n four-valued predicates; fair iteration from fixed initial support reaches least fixed point per stratum. Conditional argument, not mechanised theorem.","Consistent alternate historical models are not necessarily admissible for a specific independently pinned qualification target."]};
}
const result=qualify(JSON.parse(readFileSync(process.argv[2],'utf8')));console.log(JSON.stringify(result,null,2));if(result.stats.failed.length)process.exitCode=1;
