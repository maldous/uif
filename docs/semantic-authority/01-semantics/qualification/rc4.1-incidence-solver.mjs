// RC4.1 direct-reference bounded structural solver. Node 18+.
import {readFileSync} from 'node:fs';
function structural(c){
 const bounds=s=>s==="1"?[1,1]:/^\d+\.\.(\d+|\*)$/.test(s)?[+s.split("..")[0],s.endsWith("*")?Infinity:+s.split("..")[1]]:null;
 const refs=c.fields.filter(f=>f.resolution!=="—"),families=c.families.map(f=>f.name),sorts=[...families,"TypedReference"],n=Object.fromEntries(sorts.map(t=>[t,1]));
 // Choose population satisfying each positive inverse lower bound, within this catalogue's direct-reference fragment.
 for(let i=0;i<sorts.length;i++){let changed=false;for(const f of refs){const targets=f.target.split("/"),[lo,hi]=bounds(f.inverse);if(lo&&targets.length!==1)throw Error("unsupported positive union inverse lower bound");if(lo){const required=Math.ceil(n[targets[0]]*lo/bounds(f.forward)[1]);if(n[f.record]<required){n[f.record]=required;changed=true}}}if(!changed)break;if(i===sorts.length-1)throw Error("population closure not reached")}
 const nodes=sorts.flatMap(t=>Array.from({length:n[t]},(_,i)=>({id:t+":"+i,sort:t})));
 const by=Object.fromEntries(sorts.map(t=>[t,nodes.filter(x=>x.sort===t)]));
 const edges=[];
 for(const f of refs){
 const src=by[f.record],dst=f.target.split("/").flatMap(t=>by[t]),[lo,hi]=bounds(f.forward),[il,ih]=bounds(f.inverse);
 // Backtracking solver enumerates subsets of target IDs per source; respects both directional bounds.
 const choices=[];function choose(i,selected){if(selected.length>hi)return;if(i===dst.length){if(selected.length>=lo)choices.push([...selected]);return}choose(i+1,selected);selected.push(dst[i].id);choose(i+1,selected);selected.pop()}choose(0,[]);
 const counts=new Map(dst.map(d=>[d.id,0]));const picked=[];let tried=0;
 function solve(i){if(i===src.length)return [...counts.values()].every(k=>k>=il&&k<=ih);for(const choice of choices){tried++;if(choice.some(t=>counts.get(t)>=ih))continue;for(const t of choice)counts.set(t,counts.get(t)+1);picked.push(choice);if(solve(i+1))return true;picked.pop();for(const t of choice)counts.set(t,counts.get(t)-1)}return false}
 if(!solve(0))throw Error("unsatisfied "+f.record+"."+f.field);
 for(let i=0;i<src.length;i++)for(const t of picked[i])edges.push({source:src[i].id,field:f.field,target:t});
 }
 const validate=(ns,es)=>{
 const errors=[],byId=new Map(ns.map(x=>[x.id,x.sort]));if(byId.size!==ns.length)errors.push("duplicate node identity");
 for(const t of sorts)if(!ns.some(x=>x.sort===t))errors.push("empty sort:"+t);
 const keys=new Set();for(const e of es){const k=JSON.stringify([e.source,e.field,e.target]);if(keys.has(k))errors.push("duplicate edge:"+k);keys.add(k);const f=refs.find(f=>f.record===byId.get(e.source)&&f.field===e.field);if(!f||!f.target.split("/").includes(byId.get(e.target)))errors.push("invalid typed edge:"+k)}
 for(const f of refs){const [l,h]=bounds(f.forward),[il,ih]=bounds(f.inverse);for(const s of ns.filter(x=>x.sort===f.record)){const k=es.filter(e=>e.source===s.id&&e.field===f.field).length;if(k<l||k>h)errors.push("forward:"+s.id+"."+f.field)}for(const t of ns.filter(x=>f.target.split("/").includes(x.sort))){const k=es.filter(e=>e.target===t.id&&e.field===f.field&&byId.get(e.source)===f.record).length;if(k<il||k>ih)errors.push("inverse:"+f.record+"."+f.field+"->"+t.id)}}
 return errors;
 };
 const errors=validate(nodes,edges);
 const mandatory=edges.filter(e=>bounds(refs.find(f=>f.record===nodes.find(n=>n.id===e.source).sort&&f.field===e.field).forward)[0]>0);
 const deletions=mandatory.map(e=>({edge:e,rejected:validate(nodes,edges.filter(x=>x!==e)).length>0}));
 const absent=nodes.map(n=>({node:n.id,rejected:validate(nodes.filter(x=>x!==n),edges.filter(e=>e.source!==n.id&&e.target!==n.id)).length>0}));
 const encode=(ns,es)=>ns.map(n=>({id:n.id,sort:n.sort,refs:es.filter(e=>e.source===n.id).map(e=>[e.field,e.target])}));
 const decode=rows=>({nodes:rows.map(({id,sort})=>({id,sort})),edges:rows.flatMap(r=>r.refs.map(([field,target])=>({source:r.id,field,target})))});
 const canonical=xs=>xs.map(x=>JSON.stringify(x)).sort().join("\n");
 const decoded=decode(encode(nodes,edges)),roundtrip=canonical(nodes)===canonical(decoded.nodes)&&canonical(edges)===canonical(decoded.edges);
 return {scope:"Direct-reference incidence only: finite disjoint record sorts, one opaque TypedReference sort, typed binary relations, forward/inverse bounds, nonempty sorts, unique edge tuples. No nested reference semantics, actual primitive values, ordered/bag occurrences, identity/ownership/time, full record validity or C01–C50 entailment. The 97 family sorts are not the set of instantiated semantic concrete TypeDefinitions. Union inverse lower bounds zero in this catalogue. Field-local solving is complete for fixed population and simple edge sets because this fragment contains no cross-field constraints.",stats:{families:families.length,nodes:nodes.length,edges:edges.length,referenceRelations:refs.length,errors:errors.length,mandatoryDeletionCases:deletions.length,mandatoryDeletionRejected:deletions.filter(x=>x.rejected).length,nodeDeletionCases:absent.length,nodeDeletionRejected:absent.filter(x=>x.rejected).length,roundtrip},witness:{nodes,edges},errors,mutations:{deletions,absent},projectionTheorem:"For finite simple typed incidence graphs with unique node IDs, encode lists every node and every outgoing field/target pair. Decode reconstructs each original node and edge exactly once. Thus decode(encode(G))=G modulo ordering, by elementwise identity. This is a conditional mathematical derivation for this fragment, not a machine-checked whole-model equivalence."};
}
console.log(JSON.stringify(structural(JSON.parse(readFileSync(process.argv[2],'utf8'))),null,2));
