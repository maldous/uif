// RC4.2 proposed structural correction checks. Node.js 18+.
import {readFileSync} from 'node:fs';
const c=JSON.parse(readFileSync(process.argv[2],'utf8'));
const checks=[];const check=(id,pass,detail)=>checks.push({id,pass,detail});
const ids=new Set(c.contracts.map(x=>x.id)),names=new Set([...c.families.map(x=>x.name),...c.primitives.map(x=>x.name),...c.enumerations.map(x=>x.name)]);
const df=c.structures.find(x=>x.name==="DisclosureFrame"),facets=c.enumerations.filter(x=>x.name==="DisclosureFacet");
check("D01",df.components.every(x=>names.has(x.target)),df.components.map(x=>x.target));
check("D02",facets.length===9&&new Set(facets.map(x=>x.value)).size===9,facets.map(x=>x.value));
check("D03",ids.has("C51")&&df.components.length===8,"DisclosureFrame exact product structure");
check("D04",c.operatorSignatures.find(x=>x.code==="supports").interpretation.includes("(0,0)")&&c.contracts.find(x=>x.id==="C18").contract.includes("nonknown ValueStatus"),"Known zero support explicitly distinct from incomplete evaluation");
check("D05",c.enumerations.find(e=>e.name==="CombiningPolicy"&&e.value==="explicitPriority").meaning.includes("deny dominates"),"Summary aligned with normative C38 priority");
check("D06",c.contracts.find(x=>x.id==="C26").contract.includes("not mathematical identity"),"Digest wording aligned with C49");
check("D07",c.contracts.find(x=>x.id==="C32").contract.includes("explicit immutable root-declared representation")&&c.operatorSignatures.find(x=>x.code==="feature").interpretation.includes("C41"),"Feature signature and governing contract aligned");
check("D08",["supportExists","supportForall"].every(id=>c.operatorSignatures.find(x=>x.code===id).interpretation.includes("Incomplete evaluation returns nonknown")), "Complete-range support quantifier contract aligned");
console.log(JSON.stringify(checks,null,2));if(checks.some(x=>!x.pass))process.exitCode=1;
