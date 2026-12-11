// Finite many-sorted representation lemma executable checks; Node 18+.
import {readFileSync} from 'node:fs';
function qualify(w){
 const cp=x=>JSON.parse(JSON.stringify(x)),key=x=>JSON.stringify(x),eq=(x,y)=>key(x)===key(y),distinct=xs=>new Set(xs.map(key)).size===xs.length,sort=xs=>[...xs].sort((x,y)=>key(x)<key(y)?-1:key(x)>key(y)?1:0);
 // Typed finite relational signature. Function symbols interpreted by total single-valued graphs.
 const sig={sorts:["Revision","Partition","Value","Claim","Criterion","AssessmentStatus","Bool"],relations:{Visible:["Revision"],Selected:["Partition","Revision"],Supersedes:["Revision","Revision"],Expected:["Claim","Criterion","Revision"],Submitted:["Claim","Criterion","Revision"],Pass:[],ObserverWithheld:[]},functions:{payload:{args:["Revision"],result:"Value"},assessed:{args:["Criterion"],result:"AssessmentStatus"},accepted:{args:[],result:"Bool"}},constants:{currentPartition:"Partition",requiredClaim:"Claim"}};
 const M={domains:{Revision:["r1","r2"],Partition:["P","Q"],Value:["0","1"],Claim:["quality"],Criterion:["scoreIsOne"],AssessmentStatus:["pass","fail","unknown","conflict"],Bool:["true","false"]},relations:{Visible:w.d.s.visible.map(x=>[x.id[3]]),Selected:w.d.s.active?[[w.w.partition,w.d.s.active.id[3]]]:[],Supersedes:[["r2","r1"]],Expected:w.d.cv.expected.map(x=>[x[0],x[1],x[3][3]]),Submitted:w.sub.map(x=>[x[0],x[1],x[3][3]]),Pass:w.d.cv.pass?[[]]:[],ObserverWithheld:w.d.observation.payload.status==="withheld"?[[]]:[]},functions:{payload:[["r1",String(w.w.firstValue)],["r2",String(w.w.secondValue)]],assessed:[["scoreIsOne",w.d.a.status]],accepted:[[String(w.d.accepted)]]},constants:{currentPartition:w.w.partition,requiredClaim:"quality"}};
 function require(ok,msg){if(!ok)throw Error(msg)}
 function exactKeys(obj,names){return eq(sort(Object.keys(obj)),sort(names))}
 function product(domains,types){return types.reduce((xs,s)=>xs.flatMap(x=>domains[s].map(v=>[...x,v])),[[]])}
 function validate(m){
  require(exactKeys(m.domains,sig.sorts)&&exactKeys(m.relations,Object.keys(sig.relations))&&exactKeys(m.functions,Object.keys(sig.functions))&&exactKeys(m.constants,Object.keys(sig.constants)),"signature mismatch");
  for(const s of sig.sorts)require(m.domains[s].length&&distinct(m.domains[s])&&m.domains[s].every(x=>typeof x==="string"),"sort population");
  function typed(t,ss){return Array.isArray(t)&&t.length===ss.length&&t.every((x,i)=>m.domains[ss[i]].includes(x))}
  for(const [n,ss] of Object.entries(sig.relations))require(distinct(m.relations[n])&&m.relations[n].every(t=>typed(t,ss)),"relation:"+n);
  for(const [n,f] of Object.entries(sig.functions)){const rows=m.functions[n];require(rows.every(t=>typed(t,[...f.args,f.result]))&&distinct(rows.map(t=>t.slice(0,-1)))&&rows.length===product(m.domains,f.args).length,"function:"+n)}
  for(const [n,s] of Object.entries(sig.constants))require(m.domains[s].includes(m.constants[n]),"constant:"+n);
  return true
 }
 function encode(m){validate(m);return [...sig.sorts.flatMap(s=>m.domains[s].map(v=>["element",s,v])),...Object.entries(m.relations).flatMap(([n,rows])=>rows.map(t=>["relation",n,...t])),...Object.entries(m.functions).flatMap(([n,rows])=>rows.map(t=>["function",n,...t])),...Object.entries(m.constants).map(([n,v])=>["constant",n,v])]}
 function decode(g){
  require(Array.isArray(g)&&distinct(g),"duplicate or invalid row");
  const m={domains:Object.fromEntries(sig.sorts.map(s=>[s,[]])),relations:Object.fromEntries(Object.keys(sig.relations).map(n=>[n,[]])),functions:Object.fromEntries(Object.keys(sig.functions).map(n=>[n,[]])),constants:{}};
  for(const row of g){require(Array.isArray(row)&&row.length>=2,"row");const [tag,n,...t]=row;
   if(tag==="element"){require(Object.hasOwn(m.domains,n)&&t.length===1,"element");m.domains[n].push(t[0])}
   else if(tag==="relation"){require(Object.hasOwn(m.relations,n),"relation symbol");m.relations[n].push(t)}
   else if(tag==="function"){require(Object.hasOwn(m.functions,n),"function symbol");m.functions[n].push(t)}
   else if(tag==="constant"){require(Object.hasOwn(sig.constants,n)&&!Object.hasOwn(m.constants,n)&&t.length===1,"constant");m.constants[n]=t[0]}
   else throw Error("tag")
  }validate(m);return m
 }
 function semanticEqual(x,y){validate(x);validate(y);const setEq=(a,b)=>a.length===b.length&&a.every(v=>b.some(z=>eq(v,z)));
  return sig.sorts.every(s=>setEq(x.domains[s],y.domains[s]))&&Object.keys(sig.relations).every(n=>setEq(x.relations[n],y.relations[n]))&&Object.keys(sig.functions).every(n=>setEq(x.functions[n],y.functions[n]))&&Object.keys(sig.constants).every(n=>x.constants[n]===y.constants[n])
 }
 const tests=[],t=(id,description,actual,expected,cases=1)=>tests.push({id,description,actual,expected,cases,pass:eq(actual,expected)});
 const g=encode(M);
 t("P01","Reconstruct common theory structure, retaining every declared sort, relation, function and constant",semanticEqual(M,decode(g)),true);
 t("P02","Graph inverse law modulo row order",eq(sort(encode(decode(g))),sort(g)),true);
 t("P03","Permutation does not affect reconstructed interpretation",semanticEqual(M,decode([...g].reverse())),true);
 const mut=[
 ["duplicate row",x=>x.push(x[0])],["unknown relation",x=>x.push(["relation","Invented","r1"])],["wrong arity",x=>x.push(["relation","Visible","r1","r2"])],["ill-typed argument",x=>x.push(["relation","Visible","P"])],["missing function result",x=>x.splice(x.findIndex(r=>r[0]==="function"&&r[1]==="payload"),1)],["nonfunctional graph",x=>x.push(["function","payload","r1",M.functions.payload[0][1]==="0"?"1":"0"])],["duplicate constant",x=>x.push(["constant","currentPartition","Q"])]
 ];
 for(let i=0;i<mut.length;i++){const x=cp(g);mut[i][1](x);let rejected=false;try{decode(x)}catch{rejected=true}t("P"+(4+i),mut[i][0],rejected,true)}
 let cases=0,fail=[];
 // Vary all revision payloads, visible population, selected tuple, zero-arity relation truth and acceptance function.
 for(let a=0;a<2;a++)for(let b=0;b<2;b++)for(let vis=0;vis<4;vis++)for(const active of [null,"r1","r2"])for(const pass of [false,true])for(const accepted of [false,true]){
  const x=cp(M);x.functions.payload=[["r1",String(a)],["r2",String(b)]];x.relations.Visible=["r1","r2"].filter((_,i)=>vis&(1<<i)).map(s=>[s]);x.relations.Selected=active?[["P",active]]:[];x.relations.Pass=pass?[[]]:[];x.functions.accepted=[[String(accepted)]];
  const y=encode(x),z=decode(y);cases++;if(!semanticEqual(x,z)||!eq(sort(encode(z)),sort(y)))fail.push({a,b,vis,active,pass,accepted})
 }
 t("P11","Exhaustive representation roundtrip across declared variable substructure; not all variations satisfy theory",fail,[],cases);
 // Same local identifier in different sorts is preserved by sort qualification.
 const x=cp(M);x.domains.Partition.push("r1");t("P12","Sort-qualified local name collision remains distinct",semanticEqual(x,decode(encode(x))),true);
 return {scope:"Representation theorem for finite many-sorted first-order structures under fixed signature, exact finite sort populations and total function graphs. Executed example projects selected relations/functions of E32 witness, not complete UIF theory or actual external projection. Graph rows are internal unrestricted representation, not authorised disclosure. Arbitrary generated structures used to test representation need not satisfy normative axioms. No external serialization/byte canonicalization or independent machine-checked proof.",signature:sig,model:M,encoding:g,stats:{checks:tests.length,passed:tests.filter(x=>x.pass).length,countedCases:tests.reduce((a,t)=>a+t.cases,0)},tests,proof:["For fixed finite signature Σ, encode every element as a sort-qualified element row, each relation tuple as a symbol-qualified ordered tuple row (including zero arity), each function graph tuple as a symbol-qualified argument/result row, and each constant as a symbol-qualified row.","Decoding partitions by row tag and symbol, reconstructs exactly the domains and interpretations; validation ensures no unknown symbols, malformed tuples, missing constants or nontotal/nonfunctional graphs. Distinct tags and symbol names prevent ambiguity. For each well-formed finite Σ-structure M, D(E(M))=M up to ordering of set-valued tables.","Conversely, for every valid graph G in this encoding domain, E(D(G))=G modulo row permutation. This is not a claim about arbitrary graphs outside the admitted domain.","For any many-sorted first-order formula φ and sort-respecting variable assignment α, satisfaction is preserved and reflected by E/D: induction on terms preserves constants and function application; atomic equality and relations are unchanged; Boolean connectives follow by induction; quantification ranges over the same typed domain. Hence every theorem of a theory T is preserved under this isomorphism, conditional on having an exact Σ-interpretation and valid encoding.","This gives a general representation lemma, not proof of translation adequacy of RC4.2's natural-language contracts, not full actual projection equivalence for any lossy external mapping, and not noninterference for unrestricted internal graphs."]};
}
const r=qualify(JSON.parse(readFileSync(process.argv[2],'utf8')).result.witness);console.log(JSON.stringify(r,null,2));if(r.stats.passed!==r.stats.checks)process.exitCode=1;
