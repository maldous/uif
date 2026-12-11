// Run exact original oracle with supplemental Unicode probes. Node 18+.
import {readFileSync} from 'node:fs';
const s=readFileSync(process.argv[2],'utf8'),c=JSON.parse(readFileSync(process.argv[3],'utf8'));
const b=s.slice(s.indexOf('function qualify(c)'),s.indexOf('\nconst r=qualify(')),at=b.lastIndexOf(' return {scope:');
const r=new Function('c',b.slice(0,at)+"\n const u=V(\"s\",\"\\u00e9\"),v=V(\"s\",\"e\\u0301\"),a=V(\"se\",[u,v]),b=V(\"se\",[v,u]);\n t(\"U1\",\"C27\",\"Distinct Unicode scalar sequences remain distinct and set permutation invariant\",eq(project(a),project(b))&&equal(a,b),true);\n t(\"U2\",\"C03/C27\",\"Unpaired surrogate rejected\",reject(V(\"s\",\"\\ud800\")),true);\n t(\"U3\",\"C27\",\"Case and normalization remain distinct\",equal(u,v),false);\n"+b.slice(at)+'\nreturn qualify(c);')(c);console.log(JSON.stringify(r.tests.filter(t=>t.id.startsWith('U')),null,2));
