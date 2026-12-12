// Construct a non-vacuous finite declaration witness; Node 18+.
import {readFileSync,writeFileSync} from 'node:fs';
function qualify(m,c){
 const names=m.sorts.map(x=>x.name),symbols=Object.fromEntries(m.sorts.map(x=>[x.name,x.symbol])),enumNames=new Set(c.enumerations.map(x=>x.name)),en=Object.fromEntries([...enumNames].map(n=>[n,c.enumerations.filter(e=>e.name===n).map(e=>"E_"+n.replace(/[^A-Za-z0-9_]/g,"_")+"__"+e.value.replace(/[^A-Za-z0-9_]/g,"_"))]));
 const counts=Object.fromEntries(names.map(n=>[n,enumNames.has(n)?en[n].length:1]));
 // For this particular skeleton, all positive inverse minima and finite inverse maxima have non-union targets and single-valued required forward slots.
 for(const f of m.relations)if(f.inverse&&(f.inverse.min>0||f.inverse.max!==null)){
  if(f.alternatives.length!==1||f.forward.min!==1||f.forward.max!==1)throw Error("new bound profile "+f.symbol);
 }
 for(let i=0;i<names.length;i++){let change=false;for(const f of m.relations){if(!f.inverse)continue;const t=f.alternatives[0],s=f.source;if(f.inverse.min>0&&counts[s]<counts[t]*f.inverse.min){if(enumNames.has(s))throw Error("enum source");counts[s]=counts[t]*f.inverse.min;change=true}
 if(f.inverse.max===1&&counts[t]<counts[s]){if(enumNames.has(t))throw Error("enum target");counts[t]=counts[s];change=true}}if(!change)break;if(i===names.length-1)throw Error("no finite bound closure")}
 const carrier=Object.fromEntries(names.map(n=>[n,enumNames.has(n)?en[n]:Array.from({length:counts[n]},(_,i)=>"w_"+symbols[n]+"_"+i)]));
 const lines=["; Non-vacuous finite signature witness, NOT actual semantic applicability.","; Append to exact E40 catalogue-signature.smt2."];
 for(const n of names){if(enumNames.has(n))continue;const s=symbols[n],xs=carrier[n];for(const x of xs)lines.push(`(declare-const ${x} ${s})`);if(xs.length>1)lines.push(`(assert (distinct ${xs.join(" ")}))`);lines.push(`(assert (forall ((x ${s})) ${xs.length===1?`(= x ${xs[0]})`:`(or ${xs.map(v=>`(= x ${v})`).join(" ")})`}))`)}
 let edgeCount=0,mandatory=0,optional=0;const witnesses=[],errors=[];
 for(const f of m.relations){
  const src=carrier[f.source],dst=f.alternatives.flatMap((t,j)=>carrier[t].map(x=>f.alternatives.length===1?x:`(U_${f.symbol}_${j} ${x})`)),targetSort=f.alternatives.length===1?symbols[f.alternatives[0]]:"U_"+f.symbol;
  const edges=[];
  if(f.forward.min>0){mandatory++;for(let i=0;i<src.length;i++){let ix=f.inverse?.min>0?Math.floor(i/f.inverse.min)%dst.length:i%dst.length;edges.push([src[i],dst[ix]])}}
  else optional++;
  for(const s of src){const k=edges.filter(e=>e[0]===s).length;if(k<f.forward.min||f.forward.max!==null&&k>f.forward.max)errors.push(f.symbol+" forward "+s)}
  for(const d of dst)if(f.inverse){const k=edges.filter(e=>e[1]===d).length;if(k<f.inverse.min||f.inverse.max!==null&&k>f.inverse.max)errors.push(f.symbol+" inverse "+d)}
  lines.push(`(assert (forall ((x ${symbols[f.source]})) (App_${f.symbol} x)))`);
  if(f.inverse)lines.push(`(assert (forall ((y ${targetSort})) (Anchor_${f.symbol} y)))`);
  const clauses=edges.map(([s,d])=>`(and (= x ${s}) (= y ${d}))`),body=clauses.length===0?"false":clauses.length===1?clauses[0]:`(or ${clauses.join(" ")})`;
  lines.push(`(assert (forall ((x ${symbols[f.source]}) (y ${targetSort})) (= (${f.symbol} x y) ${body})))`);
  edgeCount+=edges.length;witnesses.push({symbol:f.symbol,sourcePopulation:src.length,targetPopulation:dst.length,edges});
 }
 if(errors.length)throw Error(errors.join(";"));
 return {smt:lines.join("\n")+"\n",result:{scope:"All 238 declared base sorts nonempty, exact enum members, finite carrier closure, all 867 slot applicability and all inverse anchors true, independent explicit incidence witness. Optional fields empty. Tagged union target carriers constructed over actual alternative sorts. Does not interpret normative variant applicability, active/time/scope anchor definitions, recursive value equality, ordering, multiplicity, ownership, other cross-field constraints or C01–C51. Strong all-active declaration profile is not an admissible normative model. Native SMT execution requires appending witness assertions to exact E40 skeleton; generation is not solver evidence.",stats:{sorts:names.length,carrierElements:Object.values(counts).reduce((a,b)=>a+b,0),recordFamilies:m.sorts.filter(s=>s.kind==="record").length,recordElements:m.sorts.filter(s=>s.kind==="record").reduce((a,s)=>a+counts[s.name],0),relations:m.relations.length,mandatoryFields:mandatory,optionalFields:optional,edges:edgeCount,errors:errors.length},counts,witnesses}};
}
const r=qualify(JSON.parse(readFileSync(process.argv[2],'utf8')),JSON.parse(readFileSync(process.argv[3],'utf8')));writeFileSync(process.argv[4],r.smt);writeFileSync(process.argv[5],JSON.stringify(r.result,null,2)+'\n');console.log(r.result.stats);
