// Selected normative variant refinement over the exact E40 declaration signature.
// This is a finite interpretation of tagged slots, not the full catalogue theory.
// All original 1404 assertion bodies are retained.
import {readFileSync,writeFileSync} from 'node:fs';
const [sigPath,manifestPath,catPath,out]=process.argv.slice(2);
const sig=readFileSync(sigPath,'utf8'),m=JSON.parse(readFileSync(manifestPath,'utf8')),c=JSON.parse(readFileSync(catPath,'utf8'));
const sym=Object.fromEntries(m.sorts.map(s=>[s.name,s.symbol]));
const en=(n,v)=>'E_'+n+'__'+v, vals=n=>c.enumerations.filter(e=>e.name===n).map(e=>e.value);
const es=new Set(c.enumerations.map(e=>e.name)),vs=vals('ValueSort'),statuses=vals('ValueStatus'),modes=vals('ReferenceMode'),paths=vals('PathSegmentKind');
const counts=Object.fromEntries(m.sorts.map(s=>[s.name,es.has(s.name)?vals(s.name).length:1]));
Object.assign(counts,{TypedReference:modes.length,ReferencePathSegment:paths.length,ValueDomain:vs.length,Value:vs.length+statuses.length-1,ValueSequence:3,TypeDefinition:4,PolicyRule:2});
for(let i=0;i<m.sorts.length;i++){let ch=false;for(const f of m.relations){if(!f.inverse)continue;const n=f.source,t=f.alternatives[0],lo=f.inverse.min,hi=f.inverse.max;if(lo>0&&counts[n]<counts[t]*lo){counts[n]=counts[t]*lo;ch=true}if(hi===1&&counts[t]<counts[n]){counts[t]=counts[n];ch=true}}if(!ch)break;if(i===m.sorts.length-1)throw Error('population closure')}
const domains=Object.fromEntries(m.sorts.map(s=>[s.name,es.has(s.name)?vals(s.name).map(v=>en(s.name,v)):Array.from({length:counts[s.name]},(_,i)=>'w_'+s.symbol+'_'+i)]));
const id=(n,i=0)=>domains[n][i], vi=s=>id('Value',vs.indexOf(s)), di=s=>id('ValueDomain',vs.indexOf(s));
const fMap=new Map(m.relations.map(f=>[f.symbol,f])), rows=new Map();
for(const f of m.relations){
 const src=domains[f.source],dst=f.alternatives.flatMap((t,j)=>domains[t].map(x=>f.alternatives.length===1?x:'(U_'+f.symbol+'_'+j+' '+x+')'));
 const edges=f.forward.min===0?[]:src.map((s,i)=>[s,dst[f.inverse?.min>0?Math.floor(i/f.inverse.min)%dst.length:i%dst.length]]);
 rows.set(f.symbol,{edges,app:[...src]});
}
const put=(n,edges,app)=>{if(!rows.has(n))throw Error(n);const r=rows.get(n);r.edges=edges;if(app!==undefined)r.app=app};
const refFields={exactRevision:['kind','logicalId','revisionId','namespace'],logicalAtBaseline:['kind','logicalId','baseline','validAt','namespace','partition','knownAt'],externalQualified:['external']};
const pathFields={field:['name'],feature:['name'],listIndex:['index'],setElement:['key'],bagOccurrence:['key','index'],mapKey:['key']};
function selectVariants(owner,tag,tagSort,tags,fieldTable){
 const prefix='C_'+owner+'__';
 put(prefix+tag,tags.map((v,i)=>[id(owner,i),en(tagSort,v)]));
 const fields=[...new Set(Object.values(fieldTable).flat())];
 for(const f of fields){const n=prefix+f,def=fMap.get(n),active=tags.flatMap((t,i)=>fieldTable[t].includes(f)?[id(owner,i)]:[]);put(n,active.map(x=>[x,id(def.alternatives[0],f==='key'?vs.indexOf('integer'):0)]),active)}
}
selectVariants('TypedReference','mode','ReferenceMode',modes,refFields);
selectVariants('ReferencePathSegment','kind','PathSegmentKind',paths,pathFields);
const col=['list','set','bag','map'],seq=['list','set','bag'];
put('R_ValueDomain__sort',vs.map(s=>[di(s),en('ValueSort',s)]));
put('R_ValueDomain__collection',col.map(s=>[di(s),en('CollectionKind',s)]),col.map(di));
put('R_ValueDomain__elementDomain',col.map(s=>[di(s),di('integer')]),col.map(di));
put('R_ValueDomain__keyDomain',[[di('map'),di('integer')]],[di('map')]);
put('R_ValueDomain__recordType',[[di('record'),id('TypeDefinition',2)]],[di('record'),di('reference')]);
put('R_ValueDomain__recordKinds',[[di('reference'),id('RecordKind')]],[di('reference')]);
put('R_ValueDomain__enumeration',[[di('enum'),id('EnumerationDefinition')]],[di('enum')]);
put('R_TypeDefinition__kind',['entity','relation','value','interface'].map((s,i)=>[id('TypeDefinition',i),en('TypeKind',s)]));
put('R_Instance__type',domains.Instance.map(x=>[x,id('TypeDefinition',0)]));
put('R_RelationType__type',domains.RelationType.map(x=>[x,id('TypeDefinition',1)]));
put('C_RecordPayload__type',domains.RecordPayload.map(x=>[x,id('TypeDefinition',2)]));
put('R_PolicyRule__decision',[[id('PolicyRule',0),en('PolicyDecision','permit')],[id('PolicyRule',1),en('PolicyDecision','deny')]]);
const payloadMap={boolean:'Boolean',integer:'Integer',decimal:'Decimal',text:'Text',identifier:'Identifier',instant:'Instant',interval:'Interval',digest:'Digest',uri:'URI',quantity:'Quantity',duration:'Duration',enum:'Identifier',reference:'TypedReference',record:'RecordPayload',list:'ValueSequence',set:'ValueSequence',bag:'ValueSequence',map:'ValueMap',logicalSupport:'LogicalSupport',proposition:'PropositionKey'};
if(vs.some(x=>!payloadMap[x]))throw Error('unmapped sort');
const valueNodes=domains.Value, nonknown=statuses.filter(x=>x!=='known');
put('C_Value__domain',[...vs.map(s=>[vi(s),di(s)]),...nonknown.map((s,i)=>[valueNodes[vs.length+i],di('integer')])]);
put('C_Value__status',[...vs.map(s=>[vi(s),en('ValueStatus','known')]),...nonknown.map((s,i)=>[valueNodes[vs.length+i],en('ValueStatus',s)])]);
const p=fMap.get('C_Value__payload');
const payload=(s)=>{const n=payloadMap[s],j=p.alternatives.indexOf(n);if(j<0)throw Error(n);return '(U_'+p.symbol+'_'+j+' '+id(n,n==='ValueSequence'?seq.indexOf(s):0)+')'};
put(p.symbol,vs.map(s=>[vi(s),payload(s)]),vs.map(vi));
put('C_ValueSequence__kind',seq.map((s,i)=>[id('ValueSequence',i),en('CollectionKind',s)]));
put('C_ValueSequence__items',domains.ValueSequence.map(x=>[x,vi('integer')]));
put('C_MapEntry__key',domains.MapEntry.map(x=>[x,vi('integer')]));
put('C_MapEntry__value',domains.MapEntry.map(x=>[x,vi('integer')]));
put('C_ValueMap__entries',domains.ValueMap.map(x=>[x,id('MapEntry')]));
// Independent formulas for the selected normative clauses.
const ax=[],add=(id,contract,body)=>ax.push({id,contract,body});
const field=n=>fMap.get(n);
const present=(n,x='x')=>{const f=field(n),dst=f.alternatives.length===1?sym[f.alternatives[0]]:'U_'+n;return '(exists ((v '+dst+')) ('+n+' '+x+' v))'};
const q=(n,b)=>'(forall ((x '+sym[n]+')) '+b+')';
function variantAxioms(owner,tag,tagSort,table,contract){
 const pre='C_'+owner+'__',fields=[...new Set(Object.values(table).flat())];
 for(const f of fields){const n=pre+f,ts=Object.keys(table).filter(t=>table[t].includes(f)),when=ts.map(t=>'('+pre+tag+' x '+en(tagSort,t)+')'),allowed=when.length===1?when[0]:'(or '+when.join(' ')+')';
 add(owner+'.'+f,contract,q(owner,'(and (= (App_'+n+' x) '+allowed+') (= '+present(n)+' '+allowed+'))'))}
}
variantAxioms('TypedReference','mode','ReferenceMode',refFields,'C04/C28/C34');
variantAxioms('ReferencePathSegment','kind','PathSegmentKind',pathFields,'C46');
const vd='R_ValueDomain__',hasSort=s=>'('+vd+'sort x '+en('ValueSort',s)+')',oneOf=ss=>'(or '+ss.map(hasSort).join(' ')+')';
for(const [f,allowed] of [['collection',col],['elementDomain',col],['keyDomain',['map']],['enumeration',['enum']]]){
 const n=vd+f,when=oneOf(allowed);add('ValueDomain.'+f,'C03/C31/C32',q('ValueDomain','(and (= (App_'+n+' x) '+when+') (= '+present(n)+' '+when+'))'))}
for(const s of col)add('ValueDomain.collection.'+s,'C32',q('ValueDomain','(=> '+hasSort(s)+' ('+vd+'collection x '+en('CollectionKind',s)+'))'));
const rt=present(vd+'recordType'),rk=present(vd+'recordKinds');
add('ValueDomain.referenceChoice','C31',q('ValueDomain','(and (= (App_'+vd+'recordType x) '+oneOf(['record','reference'])+') (= (App_'+vd+'recordKinds x) '+hasSort('reference')+') (=> '+hasSort('reference')+' (xor '+rt+' '+rk+')) (=> '+hasSort('record')+' (and '+rt+' (not '+rk+'))) (=> (not '+oneOf(['record','reference'])+') (and (not '+rt+') (not '+rk+'))))'));
add('ValueDomain.recordTypeKind','C21/C31',q('ValueDomain','(forall ((t S_TypeDefinition)) (=> ('+vd+'recordType x t) (ite '+hasSort('record')+' (R_TypeDefinition__kind t E_TypeKind__value) (or (R_TypeDefinition__kind t E_TypeKind__entity) (R_TypeDefinition__kind t E_TypeKind__relation) (R_TypeDefinition__kind t E_TypeKind__interface)))))'));
add('Value.knownPayload','C03/C31','(forall ((x S_Value)) (and (= (App_C_Value__payload x) (C_Value__status x E_ValueStatus__known)) (= '+present('C_Value__payload')+' (C_Value__status x E_ValueStatus__known))))');
for(const s of vs){const j=p.alternatives.indexOf(payloadMap[s]),tag='U_'+p.symbol+'_'+j;let extra='';
 if(seq.includes(s))extra=' (C_ValueSequence__kind (T_'+p.symbol+'_'+j+' z) '+en('CollectionKind',s)+')';
 if(s==='record')extra=' (exists ((t S_TypeDefinition)) (and (R_ValueDomain__recordType d t) (C_RecordPayload__type (T_'+p.symbol+'_'+j+' z) t)))';
 add('Value.payload.'+s,'C03/C28/C32','(forall ((x S_Value) (d S_ValueDomain) (z U_C_Value__payload)) (=> (and (C_Value__domain x d) (R_ValueDomain__sort d '+en('ValueSort',s)+') (C_Value__payload x z)) (and ((_ is '+tag+') z)'+extra+')))')}
add('ValueSequence.noMap','C28/C32','(forall ((x S_ValueSequence)) (not (C_ValueSequence__kind x E_CollectionKind__map)))');
add('MapEntry.knownKey','C28','(forall ((x S_MapEntry) (v S_Value)) (=> (C_MapEntry__key x v) (C_Value__status v E_ValueStatus__known)))');
add('Path.knownKey','C46','(forall ((x S_ReferencePathSegment) (v S_Value)) (=> (C_ReferencePathSegment__key x v) (C_Value__status v E_ValueStatus__known)))');
add('PolicyRule.declaredEffect','C38','(forall ((x S_PolicyRule) (d S_PolicyDecision)) (=> (R_PolicyRule__decision x d) (or (= d E_PolicyDecision__permit) (= d E_PolicyDecision__deny))))');
const old=[],definitions=[];
const baseLines=sig.split('\n');
function specialize(model){
 const defs=[];let n=0;
 for(const line of baseLines){let x;
  if((x=/^\(declare-sort (\S+) 0\)$/.exec(line))){const s=m.sorts.find(t=>t.symbol===x[1]);defs.push('(declare-datatypes () (('+x[1]+' '+domains[s.name].join(' ')+')))')}
  else if((x=/^\(declare-fun ((?:App_|Anchor_)(\S+)) \((\S+)\) Bool\)$/.exec(line))){
   const r=model.get(x[2]);if(!r)throw Error(line);const s=field(x[2]),active=r.app,body=x[1].startsWith('Anchor_')||active.length===domains[s.source].length?'true':active.length===0?'false':'(or '+active.map(v=>'(= x '+v+')').join(' ')+')';
   defs.push('(define-fun '+x[1]+' ((x '+x[3]+')) Bool '+body+')')
  } else if((x=/^\(declare-fun (\S+) \((\S+) (\S+)\) Bool\)$/.exec(line))){
   const r=model.get(x[1]);if(!r)throw Error(line);const terms=r.edges.map(([a,b])=>'(and (= x '+a+') (= y '+b+'))'),body=terms.length===0?'false':terms.length===1?terms[0]:'(or '+terms.join(' ')+')';
   defs.push('(define-fun '+x[1]+' ((x '+x[2]+') (y '+x[3]+')) Bool '+body+')');n++
  }else if(line.startsWith('(declare-datatypes '))defs.push(line);
  else if(line.startsWith('(assert ')||line.startsWith(';')||!line.trim())continue;
  else throw Error(line);
 }
 if(n!==m.stats.relationSymbols)throw Error('incomplete specialization');return defs.join('\n')+'\n'
}
for(const line of baseLines)if(line.startsWith('(assert '))old.push(line.slice(8,-1));
if(old.length!==1404)throw Error('original axiom count');
const forms=[...old,...ax.map(x=>x.body)],body=specialize(rows),asserts=xs=>xs.map(x=>'(assert '+x+')').join('\n')+'\n';
writeFileSync(out+'/variant.sat.smt2',body+asserts(forms)+'(check-sat)\n');
writeFileSync(out+'/variant.counterexample.smt2',body+'(assert (not (and '+forms.join('\n')+')))\n(check-sat)\n');
const mutations=[
 ['externalReferenceWithRevision','C_TypedReference__revisionId',r=>r.edges.push([id('TypedReference',modes.indexOf('externalQualified')),id('Identifier')])],
 ['knownWithoutPayload','C_Value__payload',r=>r.edges=r.edges.filter(x=>x[0]!==vi('integer'))],
 ['nonknownWithPayload','C_Value__payload',r=>r.edges.push([valueNodes[vs.length],payload('integer')])],
 ['wrongPayloadSort','C_Value__payload',r=>r.edges=r.edges.map(([x,y])=>[x,x===vi('integer')?payload('boolean'):y])],
 ['bagWrongCollectionKind','R_ValueDomain__collection',r=>r.edges=r.edges.map(([x,y])=>[x,x===di('bag')?en('CollectionKind','set'):y])],
 ['referenceBothTargets','R_ValueDomain__recordType',r=>r.edges.push([di('reference'),id('TypeDefinition',0)])],
 ['policyDerivedEffect','R_PolicyRule__decision',r=>r.edges[0][1]=en('PolicyDecision','indeterminate')],
 ['pathExtraIndex','C_ReferencePathSegment__index',r=>r.edges.push([id('ReferencePathSegment',paths.indexOf('field')),id('Integer')])]
];
for(const [name,n,mut] of mutations){const model=new Map([...rows].map(([k,r])=>[k,JSON.parse(JSON.stringify(r))]));mut(model.get(n));writeFileSync(out+'/'+name+'.smt2',specialize(model)+asserts(forms)+'(check-sat)\n')}
const result={scope:'Exact E40 slot symbols with selected tagged-shape refinements. Primitive payload values, reference resolution, Boolean abstract flags, nested equality, occurrence ordering/multiplicity, domain predicates, full temporal ownership/anchor conditions and other contracts remain uninterpreted. All non-selected applicability and anchors still active. The finite witness is not normative whole-model SAT.',stats:{baseSorts:m.sorts.length,carrierElements:Object.values(counts).reduce((a,b)=>a+b,0),recordElements:m.sorts.filter(x=>x.kind==='record').reduce((a,x)=>a+counts[x.name],0),originalAxioms:old.length,additionalAxioms:ax.length,referenceModes:modes.length,pathKinds:paths.length,valueSorts:vs.length,statuses:statuses.length,slotRelations:rows.size,mutants:mutations.length},counts,axioms:ax,queries:[['variant.sat.smt2','sat'],['variant.counterexample.smt2','unsat'],...mutations.map(([n])=>[n+'.smt2','unsat'])]};
writeFileSync(out+'/variant-manifest.json',JSON.stringify(result,null,2)+'\n');console.log(JSON.stringify(result.stats));
