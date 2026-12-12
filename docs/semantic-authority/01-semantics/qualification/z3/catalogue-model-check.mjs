// Check the explicit model by definitional specialization of the exact E40 signature.
// All original assertion bodies are preserved unchanged. Non-enum sorts receive finite
// datatype interpretations; functions/relations receive their exact explicit tables.
// This proves a selected finite interpretation, not full normative applicability.
import {readFileSync,writeFileSync} from 'node:fs';
const [sigPath,manifestPath,witnessPath,outputPath]=process.argv.slice(2);
const sig=readFileSync(sigPath,'utf8'), m=JSON.parse(readFileSync(manifestPath,'utf8')),w=JSON.parse(readFileSync(witnessPath,'utf8'));
const bySort=new Map(m.sorts.map(x=>[x.symbol,x])),byRel=new Map(w.witnesses.map(x=>[x.symbol,x]));
const axioms=[],definitions=[];let replacedSorts=0,replacedRelations=0,replacedApplicability=0,replacedAnchors=0;
for(const line of sig.split('\n')){
 let x;
 if((x=/^\(declare-sort (\S+) 0\)$/.exec(line))){
   const s=bySort.get(x[1]);if(!s)throw Error(line);
   const xs=Array.from({length:w.counts[s.name]},(_,i)=>'w_'+s.symbol+'_'+i);
   if(!xs.length)throw Error('empty sort');
   definitions.push('(declare-datatypes () (('+s.symbol+' '+xs.join(' ')+')))');replacedSorts++;
 }else if((x=/^\(declare-fun ((?:App_|Anchor_)(\S+)) \((\S+)\) Bool\)$/.exec(line))){
   if(!byRel.has(x[2]))throw Error(line);
   definitions.push('(define-fun '+x[1]+' ((x '+x[3]+')) Bool true)');
   if(x[1].startsWith('App_'))replacedApplicability++;else replacedAnchors++;
 }else if((x=/^\(declare-fun (\S+) \((\S+) (\S+)\) Bool\)$/.exec(line))){
   const r=byRel.get(x[1]);if(!r)throw Error(line);
   const clauses=r.edges.map(([s,d])=>'(and (= x '+s+') (= y '+d+'))');
   const body=clauses.length===0?'false':clauses.length===1?clauses[0]:'(or '+clauses.join(' ')+')';
   definitions.push('(define-fun '+x[1]+' ((x '+x[2]+') (y '+x[3]+')) Bool '+body+')');replacedRelations++;
 }else if(line.startsWith('(assert '))axioms.push(line.slice(8,-1));
 else if(line.startsWith('(declare-datatypes '))definitions.push(line);
 else if(line.trim()&&!line.startsWith(';'))throw Error('unexpected signature command '+line);
}
if(axioms.length!==m.stats.conditionalCardinalityAxioms||replacedRelations!==m.stats.relationSymbols||replacedApplicability!==m.stats.relationSymbols)throw Error('coverage mismatch');
const body=definitions.join('\n')+'\n';
writeFileSync(outputPath+'.sat.smt2',body+axioms.map(a=>'(assert '+a+')').join('\n')+'\n(check-sat)\n');
writeFileSync(outputPath+'.counterexample.smt2',body+'(assert (not (and '+axioms.join('\n')+')))\n(check-sat)\n');
console.log(JSON.stringify({replacedSorts,replacedRelations,replacedApplicability,replacedAnchors,originalAxioms:axioms.length,profile:'Finite explicit interpretation, exact E40 axiom bodies retained.'}));
