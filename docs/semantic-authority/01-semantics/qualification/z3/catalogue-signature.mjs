// RC4.2 catalogue declaration-signature generator; Node 18+.
import {readFileSync,writeFileSync} from 'node:fs';
function translate(c){
 const sortNames=[...new Set([...c.families.map(x=>x.name),...c.primitives.map(x=>x.name),...c.structures.map(x=>x.name),...c.enumerations.map(x=>x.name)])].sort(),enumNames=[...new Set(c.enumerations.map(x=>x.name))].sort();
 const safe=s=>s.replace(/[^A-Za-z0-9_]/g,"_"),S=s=>"S_"+safe(s);
 if(new Set(sortNames.map(S)).size!==sortNames.length)throw Error("sort name collision");
 const contracts=new Set(c.contracts.map(x=>x.id)),records=new Set(c.families.map(x=>x.name));
 const fields=[...c.fields.map(x=>({owner:x.record,name:x.field,alternatives:x.target.split("/"),forward:x.forward,inverse:x.inverse,category:"record",declaration:x})),...c.structures.flatMap(s=>s.components.map(x=>({owner:s.name,name:x.field,alternatives:x.target.split("/"),forward:x.multiplicity,inverse:"—",category:"component",declaration:x})))];
 const symbols=fields.map(f=>(f.category==="record"?"R_":"C_")+safe(f.owner)+"__"+safe(f.name));if(new Set(symbols).size!==symbols.length)throw Error("field symbol collision");
 const lines=["; Generated RC4.2 declaration-level signature; NOT a complete semantic theory.","; Uninterpreted abstract carriers, exact enum constructors, typed slot relations.","; Applicability/active anchor predicates are uninterpreted and require normative translation.","; Inverse anchors for union targets use tagged union carrier; no claim about aggregate semantic equivalence.","; This generated source is a signature/conditional cardinality skeleton; not executed by native Z3 in this run."];
 for(const n of sortNames){
  if(enumNames.includes(n)){const vals=c.enumerations.filter(e=>e.name===n).map(e=>"E_"+safe(n)+"__"+safe(e.value));if(new Set(vals).size!==vals.length)throw Error("enum symbol collision "+n);lines.push(`(declare-datatypes () ((${S(n)} ${vals.join(" ")})))`)}
  else lines.push(`(declare-sort ${S(n)} 0)`);
 }
 const bounds=s=>s==="1"?{min:1,max:1}:s==="—"?null:{min:Number(s.split("..")[0]),max:s.endsWith("*")?null:Number(s.split("..")[1])};
 const constraints=[],rows=[];
 for(let i=0;i<fields.length;i++){
  const f=fields[i],name=symbols[i],source=S(f.owner);
  if(!sortNames.includes(f.owner)||f.alternatives.some(a=>!sortNames.includes(a)))throw Error("unresolved sort "+name);
  const dst=f.alternatives.length===1?S(f.alternatives[0]):"U_"+name;
  if(f.alternatives.length>1)lines.push(`(declare-datatypes () ((${dst} ${f.alternatives.map((t,j)=>`(U_${name}_${j} (T_${name}_${j} ${S(t)}))`).join(" ")})))`);
  const app="App_"+name,anchor="Anchor_"+name;
  lines.push(`(declare-fun ${name} (${source} ${dst}) Bool)`,`(declare-fun ${app} (${source}) Bool)`);
  const b=bounds(f.forward),ib=bounds(f.inverse);if(!b||!Number.isInteger(b.min))throw Error("bounds");
  // Conditional multiplicity only: unknown applicability is not silently translated as false, but unresolved at this skeleton layer.
  const add=(kind,expr)=>{constraints.push({field:name,kind,expr});lines.push(`(assert ${expr})`)};
  if(b.min>0)add("forwardMinimum",`(forall ((a ${source})) (=> (${app} a) (exists ((b ${dst})) (${name} a b))))`);
  if(b.max===1)add("forwardMaximum",`(forall ((a ${source}) (b ${dst}) (c ${dst})) (=> (and (${app} a) (${name} a b) (${name} a c)) (= b c)))`);
  if(ib){lines.push(`(declare-fun ${anchor} (${dst}) Bool)`);if(ib.min===1)add("inverseMinimum",`(forall ((b ${dst})) (=> (${anchor} b) (exists ((a ${source})) (and (${app} a) (${name} a b)))))`);if(ib.min===2)add("inverseMinimum",`(forall ((b ${dst})) (=> (${anchor} b) (exists ((a ${source}) (c ${source})) (and (distinct a c) (${app} a) (${app} c) (${name} a b) (${name} c b)))))`);if(ib.max===1)add("inverseMaximum",`(forall ((b ${dst}) (a ${source}) (c ${source})) (=> (and (${anchor} b) (${app} a) (${app} c) (${name} a b) (${name} c b)) (= a c)))`)}
  rows.push({symbol:name,source:f.owner,alternatives:f.alternatives,category:f.category,field:f.name,forward:b,inverse:ib,exactDeclaration:f.declaration});
 }
 const reconstructedRecords=rows.filter(x=>x.category==="record").map(x=>x.exactDeclaration);
 const reconstructedStructures=c.structures.map(s=>({...s,components:rows.filter(r=>r.category==="component"&&r.source===s.name).map(r=>r.exactDeclaration)}));
 const check=(x,y)=>JSON.stringify(x)===JSON.stringify(y);
 if(!check(reconstructedRecords,c.fields)||!check(reconstructedStructures,c.structures))throw Error("declaration projection mismatch");
 const wrongContracts=c.fields.flatMap(x=>x.contracts.split(",").filter(id=>!contracts.has(id)).map(id=>({field:x.record+"."+x.field,id})));
 return {smt:lines.join("\n")+"\n",manifest:{scope:"Exact declaration signature, conditional multiplicity skeleton and lossless field/component declaration reconstruction. Not an actual interpretation of recursive values, enum applicability, ordering, bags, derived fields, temporal anchors, ownership, equality, policy or all contracts. Uninterpreted applicability may make constraints vacuous; no satisfiability or non-vacuity claimed. Not native-executed in this run.",stats:{sorts:sortNames.length,recordFamilies:records.size,enumSorts:enumNames.length,enumMembers:c.enumerations.length,fields:c.fields.length,structures:c.structures.length,components:fields.length-c.fields.length,relationSymbols:rows.length,conditionalCardinalityAxioms:constraints.length,unresolvedSorts:0,wrongContracts:wrongContracts.length,recordRoundtrip:true,structureRoundtrip:true},sorts:sortNames.map(name=>({name,symbol:S(name),kind:records.has(name)?"record":enumNames.includes(name)?"enum":"abstractCarrier"})),relations:rows,wrongContracts}};
}
const r=translate(JSON.parse(readFileSync(process.argv[2],'utf8')));writeFileSync(process.argv[3],r.smt);writeFileSync(process.argv[4],JSON.stringify(r.manifest,null,2)+'\n');console.log(r.manifest.stats);
