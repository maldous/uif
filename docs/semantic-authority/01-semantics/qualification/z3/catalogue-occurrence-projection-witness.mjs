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
Object.assign(counts,{TypedReference:6,ReferencePathSegment:paths.length,ValueDomain:vs.length,Value:vs.length+statuses.length-1+4+1,Integer:3,Bound:3,AttributeDefinition:4,FeatureValue:6,Boolean:2,LogicalSupport:4,ValueSequence:3,TypeDefinition:4,PolicyRule:2,Scope:2,ScopeAccess:2,Namespace:2,AssuranceSubjectKey:2});
for(let i=0;i<m.sorts.length;i++){let ch=false;for(const f of m.relations){if(!f.inverse)continue;const n=f.source,t=f.alternatives[0],lo=f.inverse.min,hi=f.inverse.max;if(lo>0&&counts[n]<counts[t]*lo){counts[n]=counts[t]*lo;ch=true}if(hi===1&&counts[t]<counts[n]){counts[t]=counts[n];ch=true}}if(!ch)break;if(i===m.sorts.length-1)throw Error('population closure')}
counts.RecordKind=c.families.length;
counts.Identifier=2*c.families.reduce((a,f)=>a+counts[f.name],0)+4;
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
// Interpret the Boolean primitive by exactly two values, and the LogicalSupport
// product by all four independent pairs. Extend existing known-value variants
// so every support pair and both classical Booleans have distinct value witnesses.
const b0=id('Boolean',0),b1=id('Boolean',1),supportNodes=domains.LogicalSupport;
const nonknownValues=Object.fromEntries(nonknown.map((s,i)=>[s,valueNodes[vs.length+i]]));
const boolValues=[vi('boolean'),valueNodes[vs.length+nonknown.length]];
const supportValues=[vi('logicalSupport'),...valueNodes.slice(vs.length+nonknown.length+1,vs.length+nonknown.length+4)];
if(supportValues.length!==4)throw Error('support witness count');
const supportPayloadIndex=p.alternatives.indexOf('LogicalSupport'),boolPayloadIndex=p.alternatives.indexOf('Boolean');
const valuePayload=(n,j)=>'(U_'+p.symbol+'_'+j+' '+n+')';
put('C_LogicalSupport__positive',supportNodes.map((x,i)=>[x,i&1?b1:b0]));
put('C_LogicalSupport__negative',supportNodes.map((x,i)=>[x,i&2?b1:b0]));
const oldDomains=rows.get('C_Value__domain').edges.filter(([x])=>!Object.values(nonknownValues).includes(x));
put('C_Value__domain',[...oldDomains,...Object.values(nonknownValues).map(x=>[x,di('logicalSupport')]),[boolValues[1],di('boolean')],...supportValues.slice(1).map(x=>[x,di('logicalSupport')])]);
put('C_Value__status',[...rows.get('C_Value__status').edges,...[boolValues[1],...supportValues.slice(1)].map(x=>[x,en('ValueStatus','known')])]);
const prevPayload=rows.get(p.symbol).edges.filter(([x])=>x!==vi('boolean')&&x!==vi('logicalSupport'));
const allPayload=[...prevPayload,...boolValues.map((x,i)=>[x,valuePayload(id('Boolean',i),boolPayloadIndex)]),...supportValues.map((x,i)=>[x,valuePayload(supportNodes[i],supportPayloadIndex)])];
put(p.symbol,allPayload,allPayload.map(e=>e[0]));

// Exact occurrence side tables refine E40's binary incidence relations.
// An occurrence index is representation identity, not target identity.
// All indexed slots are pinned to exact catalogue declarations.
const integerPayloadIndex=p.alternatives.indexOf('Integer');
const intZero=vi('integer'),intOne=valueNodes.at(-1);
put('C_Value__domain',[...rows.get('C_Value__domain').edges,[intOne,di('integer')]]);
put('C_Value__status',[...rows.get('C_Value__status').edges,[intOne,en('ValueStatus','known')]]);
const newPayload=[...rows.get(p.symbol).edges,[intOne,valuePayload(id('Integer',1),integerPayloadIndex)]];
put(p.symbol,newPayload,newPayload.map(e=>e[0]));
const seqTable=[[intZero,intOne],[intZero,intOne],[intZero,intZero,intOne]];
put('C_ValueSequence__items',seqTable.flatMap((xs,i)=>[...new Set(xs)].map(v=>[id('ValueSequence',i),v])));
const featureRep=['scalar','list','set','bag'],featureTable=[[],[intZero],[intOne,intZero],[intZero,intZero,intOne],[],[intZero]];
const featureOwners=[0,0,2,3,1,1]; // scalar absent/present; set; bag; empty list; list max 1
const featureStatuses=['known','known','known','known','known','unknown'];
put('R_AttributeDefinition__representation',featureRep.map((v,i)=>[id('AttributeDefinition',i),en('FeatureRepresentation',v)]));
put('R_AttributeDefinition__domain',featureRep.map((_,i)=>[id('AttributeDefinition',i),di('integer')]));
put('R_AttributeDefinition__occurrenceDomain',featureRep.map((v,i)=>[id('AttributeDefinition',i),di(v==='scalar'?'integer':v)]));
put('R_AttributeDefinition__ordered',featureRep.map((v,i)=>[id('AttributeDefinition',i),v==='list'?b1:b0]));
put('R_AttributeDefinition__distinct',featureRep.map((v,i)=>[id('AttributeDefinition',i),v==='set'?b1:b0]));
put('R_AttributeDefinition__min',featureRep.map((_,i)=>[id('AttributeDefinition',i),id('Integer',0)]));
put('R_AttributeDefinition__max',featureRep.map((v,i)=>[id('AttributeDefinition',i),id('Bound',v==='scalar'||v==='list'?0:1)]));
put('C_Bound__kind',[[id('Bound',0),en('BoundKind','finite')],[id('Bound',1),en('BoundKind','unbounded')],[id('Bound',2),en('BoundKind','finite')]]);
put('C_Bound__maximum',[[id('Bound',0),id('Integer',1)],[id('Bound',2),id('Integer',2)]],[id('Bound',0),id('Bound',2)]);
put('C_FeatureValue__feature',featureOwners.map((j,i)=>[id('FeatureValue',i),id('AttributeDefinition',j)]));
put('C_FeatureValue__populationStatus',featureStatuses.map((v,i)=>[id('FeatureValue',i),en('ValueStatus',v)]));
put('C_FeatureValue__occurrences',featureTable.flatMap((xs,i)=>[...new Set(xs)].map(v=>[id('FeatureValue',i),v])));
// Every ordered declaration in the pinned record inventory and each
// explicitly ordered composite path/argument carrier gets an occurrence
// interpretation. QualifierPattern.terms and feature populations use
// selected order/multiplicity profiles, not a global assumption of order.
const orderedNames=[
 ...c.fields.filter(f=>f.collection==='list').map(f=>'R_'+f.record+'__'+f.field),
 ...['Expression.operands','PropositionPattern.arguments','PropositionKey.arguments','ReferenceOccurrence.path','DisclosureFrame.path','QualifierPattern.terms','ValueSequence.items','FeatureValue.occurrences'].map(f=>'C_'+f.replace('.','__'))
];
if(orderedNames.length!==12||orderedNames.some(n=>!rows.has(n)))throw Error('ordered inventory mismatch');
const occurrenceTables=Object.fromEntries(orderedNames.map(n=>[n,Object.fromEntries(domains[fMap.get(n).source].map(x=>[x,rows.get(n).edges.filter(e=>e[0]===x).map(e=>e[1])]))]));
occurrenceTables.C_ValueSequence__items=Object.fromEntries(seqTable.map((xs,i)=>[id('ValueSequence',i),xs]));
occurrenceTables.C_FeatureValue__occurrences=Object.fromEntries(featureTable.map((xs,i)=>[id('FeatureValue',i),xs]));

// Independently fixed finite context, temporal metadata and scope release observations.
// Exact carrier identity is tagged by record family. This is an abstract finite
// frame interpretation; it does not claim Envelope/Revision correspondence for all records.
const recordNames=c.families.map(f=>f.name),recordSet=new Set(recordNames);
const direct=c.referencePolicies.filter(p=>p[1].split('/').every(t=>recordSet.has(t)));
const ownerPolicies=direct.filter(p=>p[4]==='targetOwnsSource');
const fieldSymbol=p=>'R_'+p[0].replace('.','__'), RK=n=>'RK_'+n, un=(n,x)=>'(record_'+n+' '+x+')', is=(n,x)=>'((_ is '+RK(n)+') '+x+')', key=(n,x)=>'('+RK(n)+' '+x+')';
if(ownerPolicies.length!==22||direct.length!==355)throw Error('reference policy population changed');
const inactive=new Set([id('Namespace',1)]),scopeB=new Set([...domains.Principal,...domains.IdentityBinding]);
const active=x=>!inactive.has(x), scope=x=>scopeB.has(x)?id('Scope',1):id('Scope',0);
const allKeys=recordNames.flatMap(n=>domains[n].map(x=>({n,x,k:key(n,x)})));
// Exact identity mapping for every finite record carrier. The mapping is a
// semantic interpretation of the carrier, not a claim that all Envelope records
// have yet been materialised in the catalogue model.
const kindId=n=>id('RecordKind',recordNames.indexOf(n));
const ids=Object.fromEntries(allKeys.map((z,i)=>[z.x,{ns:id('Identifier',0),logical:id('Identifier',2*i+2),edition:id('Identifier',2*i+3)}]));
// Two Namespace revisions deliberately share logical identity while remaining distinct editions.
ids[id('Namespace',1)].logical=ids[id('Namespace',0)].logical;
const byX=x=>allKeys.find(z=>z.x===x), dyn=c.referencePolicies.filter(p=>!p[1].split('/').every(t=>recordSet.has(t)));
const refTargets=[
 {mode:'exactRevision',target:id('Instance')},
 {mode:'logicalAtBaseline',target:id('Instance')},
 {mode:'externalQualified',target:null},
 {mode:'exactRevision',target:id('Artifact')},
 {mode:'exactRevision',target:id('Baseline')},
 {mode:'exactRevision',target:id('Namespace',1)}
];
const refRows={mode:[],kind:[],logicalId:[],revisionId:[],baseline:[],validAt:[],external:[],namespace:[],partition:[],knownAt:[]};
for(let i=0;i<refTargets.length;i++){
 const t=refTargets[i],ref=id('TypedReference',i);refRows.mode.push([ref,en('ReferenceMode',t.mode)]);
 if(t.mode==='externalQualified'){refRows.external.push([ref,id('ExternalReference')]);continue}
 const z=byX(t.target),p=ids[t.target];refRows.kind.push([ref,kindId(z.n)]);refRows.logicalId.push([ref,p.logical]);refRows.namespace.push([ref,p.ns]);
 if(t.mode==='exactRevision')refRows.revisionId.push([ref,p.edition]);
 else {refRows.baseline.push([ref,id('Baseline')]);refRows.partition.push([ref,scope(t.target)]);refRows.validAt.push([ref,id('Instant')]);refRows.knownAt.push([ref,id('Instant')])}
}
for(const [f,edges] of Object.entries(refRows))put('C_TypedReference__'+f,edges,edges.map(e=>e[0]));
const dynamicTarget={
 'RoleBinding.participant':0,'StateSnapshot.subject':0,'Observation.subject':0,'ModelGap.subject':0,'Obligation.subject':0,
 'Evidence.subjects':0,'Integrity.subject':3,'Event.subject':0,'Projection.source':0,'Completeness.dataset':4,
 'RealisationBinding.subject':0,'Signature.subject':3
};
if(dyn.length!==12||dyn.some(p=>!Object.hasOwn(dynamicTarget,p[0])))throw Error('dynamic inventory');
for(const p of dyn){const f=fMap.get(fieldSymbol(p));put(f.symbol,domains[f.source].map(x=>[x,id('TypedReference',dynamicTarget[p[0]])]))}
put('R_RoleDefinition__participantType',domains.RoleDefinition.map(x=>[x,id('TypeDefinition',0)]));
put('R_ReferenceContract__target',domains.ReferenceContract.map(x=>[x,id('TypeDefinition',0)]));
put('R_ReferenceContract__mode',domains.ReferenceContract.map(x=>[x,en('ReferenceMode','exactRevision')]));
put('R_StateMachine__subjectType',domains.StateMachine.map(x=>[x,id('TypeDefinition',0)]));
put('R_ValueDomain__recordKinds',[[di('reference'),kindId('Instance')]],[di('reference')]);
put('R_Revision__subjectId',[[id('Revision'),ids[id('Instance')].logical]]);
put('R_Revision__edition',[[id('Revision'),ids[id('Instance')].edition]]);
put('R_Revision__kind',[[id('Revision'),kindId('Instance')]]);
put('R_Revision__namespace',[[id('Revision'),id('Namespace',0)]]);
put('R_Namespace__name',domains.Namespace.map(x=>[x,id('Identifier',0)]));

const ranks=Object.fromEntries(recordNames.map(n=>[n,0]));
for(let i=0;i<recordNames.length;i++){let ch=false;for(const p of ownerPolicies){const child=p[0].split('.')[0];for(const parent of p[1].split('/'))if(ranks[child]<=ranks[parent]){ranks[child]=ranks[parent]+1;ch=true}}if(!ch)break;if(i===recordNames.length-1)throw Error('ownership schema cycle')}
// Two explicitly selected directed scope access observations, never inferred from overlap.
put('R_ScopeAccess__source',[[id('ScopeAccess',0),id('Scope',0)],[id('ScopeAccess',1),id('Scope',1)]]);
put('R_ScopeAccess__target',[[id('ScopeAccess',0),id('Scope',1)],[id('ScopeAccess',1),id('Scope',0)]]);
put('R_Attempt__state',domains.Attempt.map(x=>[x,en('AttemptState','settled')]));
// Separate exact requirement and control instance keys with actual catalogue slots.
const reqKey=id('AssuranceSubjectKey',0),ctlKey=id('AssuranceSubjectKey',1);
put('C_AssuranceSubjectKey__normative',[[reqKey,'(U_C_AssuranceSubjectKey__normative_0 '+id('Requirement')+')'],[ctlKey,'(U_C_AssuranceSubjectKey__normative_1 '+id('Control')+')']]);
put('R_AdmissionProfile__requiredSubjects',[[id('AdmissionProfile'),reqKey],[id('AdmissionProfile'),ctlKey]]);
put('R_AdmissionClaim__subjectKey',[[id('AdmissionClaim'),reqKey]]);
put('R_ControlCoverage__subjectKey',[[id('ControlCoverage'),ctlKey]]);
put('R_AdmissionClaim__requirement',[[id('AdmissionClaim'),id('Requirement')]]);
put('R_ControlCoverage__control',[[id('ControlCoverage'),id('Control')]]);
put('R_ControlCoverage__claimCoverage',[[id('ControlCoverage'),id('ClaimCoverage')]]);
put('R_AdmissionClaim__controls',[[id('AdmissionClaim'),id('Control')]]);
put('R_CoverageAttestation__expectedControls',[[id('CoverageAttestation'),id('Control')]]);
const ors=xs=>xs.length===0?'false':xs.length===1?xs[0]:'(or '+xs.join(' ')+')',ands=xs=>xs.length===0?'true':xs.length===1?xs[0]:'(and '+xs.join(' ')+')';
const eqs=(x,xs)=>ors(xs.map(v=>'(= '+x+' '+v+')'));
const choose=(xs,x,defaultValue)=>xs.reduceRight((a,[v,res])=>'(ite (= '+x+' '+v+') '+res+' '+a+')',defaultValue);
const extraDefs=[];
extraDefs.push('(declare-datatypes () ((CatalogRecord '+recordNames.map(n=>'('+RK(n)+' (record_'+n+' '+sym[n]+'))').join(' ')+')))');
// These parameters are the independent selected frame, not candidate-supplied acceptance flags.
extraDefs.push('(define-fun frameWatermark () Int 2)','(define-fun frameKnownAt () Int 2)','(define-fun frameValidAt () Int 2)');
extraDefs.push('(define-fun frameMember ((r CatalogRecord)) Bool (not '+eqs('r',allKeys.filter(z=>!active(z.x)).map(z=>z.k))+'))');
extraDefs.push('(define-fun recordSequence ((r CatalogRecord)) Int 1)');
extraDefs.push('(define-fun recordKnown ((r CatalogRecord)) Int 1)','(define-fun recordStart ((r CatalogRecord)) Int 0)','(define-fun recordEnd ((r CatalogRecord)) Int (ite '+eqs('r',allKeys.filter(z=>!active(z.x)).map(z=>z.k))+' 2 10))');
extraDefs.push('(define-fun frameActive ((r CatalogRecord)) Bool (and (frameMember r) (<= (recordSequence r) frameWatermark) (<= (recordKnown r) frameKnownAt) (<= (recordStart r) frameValidAt) (< frameValidAt (recordEnd r))))');
extraDefs.push('(define-fun frameAccepted ((r CatalogRecord)) Bool (frameActive r))');
extraDefs.push('(define-fun recordScope ((r CatalogRecord)) S_Scope (ite '+eqs('r',allKeys.filter(z=>scopeB.has(z.x)).map(z=>z.k))+' '+id('Scope',1)+' '+id('Scope',0)+'))');
extraDefs.push('(define-fun ownershipRank ((r CatalogRecord)) Int '+recordNames.reduceRight((a,n)=>'(ite '+is(n,'r')+' '+ranks[n]+' '+a+')','0')+')');
// Observation fixture records both permitted scope edges; external authenticity/authority proof remains open.
extraDefs.push('(define-fun scopeAccessObserved ((a S_ScopeAccess)) Bool true)');
extraDefs.push('(define-fun scopePermitted ((a S_Scope) (b S_Scope)) Bool (or (= a b) (exists ((p S_ScopeAccess)) (and (frameActive '+key('ScopeAccess','p')+') (scopeAccessObserved p) (R_ScopeAccess__source p a) (R_ScopeAccess__target p b)))))');
const ownershipTerms=[];
for(const p of ownerPolicies){const f=fMap.get(fieldSymbol(p)),child=f.source;
 for(const [j,parent] of f.alternatives.entries()){
  const x=un(child,'child'),y=un(parent,'owner'),dst=f.alternatives.length===1?y:'(U_'+f.symbol+'_'+j+' '+y+')';
  ownershipTerms.push(ands([is(child,'child'),is(parent,'owner'),'(App_'+f.symbol+' '+x+')','(frameActive child)','('+f.symbol+' '+x+' '+dst+')']));
 }}
extraDefs.push('(define-fun catalogueOwns ((owner CatalogRecord) (child CatalogRecord)) Bool '+ors(ownershipTerms)+')');
const ownerSourceTerms=ownerPolicies.map(p=>{const f=fMap.get(fieldSymbol(p));return ands([is(f.source,'r'),'(App_'+f.symbol+' '+un(f.source,'r')+')','(frameActive r)'])});
extraDefs.push('(define-fun catalogueOwned ((r CatalogRecord)) Bool '+ors(ownerSourceTerms)+')');
function targetExpr(f,j,v){const n=f.alternatives[j];return f.alternatives.length===1?key(n,v):key(n,'(T_'+f.symbol+'_'+j+' '+v+')')}
const targetTest=(f,j,v)=>f.alternatives.length===1?'true':'((_ is U_'+f.symbol+'_'+j+') '+v+')';
const anchorKind=(p,f,j,v)=>{
 const k=targetExpr(f,j,v),n=f.alternatives[j];
 let condition='(frameActive '+k+')';
 if(p[0]==='RelationType.type')condition=ands([condition,'(R_TypeDefinition__kind '+v+' E_TypeKind__relation)']);
 else if(p[0]==='Receipt.attempt')condition=ands([condition,'(R_Attempt__state '+v+' E_AttemptState__settled)']);
 else if(!p[7].startsWith('all applicable'))condition='(frameAccepted '+k+')';
 return ands([targetTest(f,j,v),condition])
};
for(const p of direct){
 const f=fMap.get(fieldSymbol(p)),r=rows.get(f.symbol);
 r.app=r.app.filter(active);
 const ts=f.alternatives.flatMap((n,j)=>domains[n].map(x=>({x,n,j,v:f.alternatives.length===1?x:'(U_'+f.symbol+'_'+j+' '+x+')'})));
 r.anchor=ts.filter(z=>active(z.x)&&(p[0]!=='RelationType.type'||z.x===id('TypeDefinition',1))).map(z=>z.v);
}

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
// The owner relation is the actual disjunction of all 22 normative ownership slots.
add('Ownership.unionUnique','C04/C20','(forall ((o CatalogRecord) (p CatalogRecord) (c CatalogRecord)) (=> (and (catalogueOwns o c) (catalogueOwns p c)) (= o p)))');
add('Ownership.unionRequired','C04/C20','(forall ((c CatalogRecord)) (=> (catalogueOwned c) (exists ((o CatalogRecord)) (catalogueOwns o c))))');
add('Ownership.rank','C20','(forall ((o CatalogRecord) (c CatalogRecord)) (=> (catalogueOwns o c) (< (ownershipRank o) (ownershipRank c))))');
add('Ownership.ownerScope','C04','(forall ((o CatalogRecord) (c CatalogRecord)) (=> (catalogueOwns o c) (= (recordScope o) (recordScope c))))');
for(const p of direct){
 const f=fMap.get(fieldSymbol(p)),src=sym[f.source],dst=f.alternatives.length===1?sym[f.alternatives[0]]:'U_'+f.symbol,sourceKey=key(f.source,'x');
 add(p[0]+'.frameAnchor','C20/C15','(forall ((v '+dst+')) (= (Anchor_'+f.symbol+' v) '+ors(f.alternatives.map((_,j)=>anchorKind(p,f,j,'v')))+'))');
 // General direct applicability in this finite profile. Variant-dependent ValueDomain
 // applicability is already separately constrained by the E46 tag equations.
 if(!['ValueDomain.collection','ValueDomain.elementDomain','ValueDomain.keyDomain','ValueDomain.recordType','ValueDomain.recordKinds','ValueDomain.enumeration'].includes(p[0]))
  add(p[0]+'.frameApplicable','C04/C20','(forall ((x '+src+')) (= (App_'+f.symbol+' x) (frameActive '+sourceKey+')))');
 add(p[0]+'.scope','C04/C20','(forall ((x '+src+') (v '+dst+')) (=> (and (App_'+f.symbol+' x) ('+f.symbol+' x v)) '+ors(f.alternatives.map((_,j)=>ands([targetTest(f,j,'v'),'(scopePermitted (recordScope '+sourceKey+') (recordScope '+targetExpr(f,j,'v')+'))'])))+'))');
}
// Structural overrides that can be derived from actual pinned catalogue fields.
add('State.initialDimension','C07/C19','(forall ((d S_StateDimension) (s S_State)) (=> (R_StateDimension__initial d s) (R_State__dimension s d)))');
add('Receipt.settledExact','C10/C20','(forall ((a S_Attempt)) (= (R_Attempt__state a E_AttemptState__settled) (exists ((r S_Receipt)) (and (App_R_Receipt__attempt r) (R_Receipt__attempt r a)))))');
add('RoleBinding.exactOwner','C06','(forall ((b S_RoleBinding) (r S_Relation) (t S_RelationType) (d S_RoleDefinition)) (=> (and (R_RoleBinding__owner b r) (R_Relation__type r t) (R_RoleBinding__role b d)) (R_RoleDefinition__owner d t)))');
// Profile population source is independently fixed for this bounded witness, not derived from submitted claims.
extraDefs.push('(define-fun trustedSubject ((p S_AdmissionProfile) (k S_AssuranceSubjectKey)) Bool (and (= p '+id('AdmissionProfile')+') '+eqs('k',[reqKey,ctlKey])+'))');
extraDefs.push('(define-fun trustedSpec ((c S_AdmissionClaim) (s S_CriterionSpecification)) Bool (and (= c '+id('AdmissionClaim')+') (= s '+id('CriterionSpecification')+')))');
add('Assurance.profileExact','C22/C45','(forall ((p S_AdmissionProfile) (k S_AssuranceSubjectKey)) (= (R_AdmissionProfile__requiredSubjects p k) (trustedSubject p k)))');
add('Assurance.claimExact','C22/C45','(forall ((p S_AdmissionProfile) (k S_AssuranceSubjectKey)) (=> (and (trustedSubject p k) (exists ((r S_Requirement)) (C_AssuranceSubjectKey__normative k (U_C_AssuranceSubjectKey__normative_0 r)))) (exists ((c S_AdmissionClaim)) (and (R_AdmissionClaim__profile c p) (R_AdmissionClaim__subjectKey c k) (forall ((d S_AdmissionClaim)) (=> (and (R_AdmissionClaim__profile d p) (R_AdmissionClaim__subjectKey d k)) (= c d)))))))');
add('Assurance.claimNormative','C45','(forall ((c S_AdmissionClaim) (k S_AssuranceSubjectKey) (r S_Requirement)) (=> (and (R_AdmissionClaim__subjectKey c k) (R_AdmissionClaim__requirement c r)) (C_AssuranceSubjectKey__normative k (U_C_AssuranceSubjectKey__normative_0 r))))');
add('Assurance.controlNormative','C45','(forall ((c S_ControlCoverage) (k S_AssuranceSubjectKey) (r S_Control)) (=> (and (R_ControlCoverage__subjectKey c k) (R_ControlCoverage__control c r)) (C_AssuranceSubjectKey__normative k (U_C_AssuranceSubjectKey__normative_1 r))))');
add('Assurance.claimCoverageExact','C22','(forall ((a S_CoverageAttestation) (p S_AdmissionProfile) (c S_AdmissionClaim)) (=> (and (R_CoverageAttestation__profile a p) (R_AdmissionClaim__profile c p)) (exists ((x S_ClaimCoverage)) (and (R_ClaimCoverage__attestation x a) (R_ClaimCoverage__claim x c) (forall ((y S_ClaimCoverage)) (=> (and (R_ClaimCoverage__attestation y a) (R_ClaimCoverage__claim y c)) (= x y)))))))');
add('Assurance.controlCoverageExact','C22/C45','(forall ((a S_CoverageAttestation) (p S_AdmissionProfile) (k S_AssuranceSubjectKey)) (=> (and (R_CoverageAttestation__profile a p) (trustedSubject p k) (exists ((r S_Control)) (C_AssuranceSubjectKey__normative k (U_C_AssuranceSubjectKey__normative_1 r)))) (exists ((x S_ControlCoverage)) (and (R_ControlCoverage__attestation x a) (R_ControlCoverage__subjectKey x k) (forall ((y S_ControlCoverage)) (=> (and (R_ControlCoverage__attestation y a) (R_ControlCoverage__subjectKey y k)) (= x y)))))))');
add('Assurance.criterionSpecExact','C22','(forall ((c S_AdmissionClaim) (s S_CriterionSpecification)) (= (R_AdmissionClaim__criteria c s) (trustedSpec c s)))');
add('Assurance.criterionCoverageExact','C22','(forall ((c S_ClaimCoverage) (a S_AdmissionClaim) (s S_CriterionSpecification)) (=> (and (R_ClaimCoverage__claim c a) (trustedSpec a s)) (exists ((x S_CriterionCoverage)) (and (R_CriterionCoverage__claimCoverage x c) (R_CriterionCoverage__specification x s) (forall ((y S_CriterionCoverage)) (=> (and (R_CriterionCoverage__claimCoverage y c) (R_CriterionCoverage__specification y s)) (= x y)))))))');

// The identity and resolution functions consume the actual TypedReference slots.
extraDefs.push('(define-fun recordKindOf ((r CatalogRecord)) S_RecordKind '+recordNames.reduceRight((a,n)=>'(ite '+is(n,'r')+' '+kindId(n)+' '+a+')',kindId(recordNames[0]))+')');
for(const [fun,part] of [['recordNamespaceOf','ns'],['recordLogicalOf','logical'],['recordEditionOf','edition']]){
 extraDefs.push('(define-fun '+fun+' ((r CatalogRecord)) S_Identifier '+choose(allKeys.map(z=>[z.k,ids[z.x][part]]),'r',id('Identifier',0))+')');
}
extraDefs.push('(define-fun exactMatch ((t S_TypedReference) (r CatalogRecord)) Bool (and (C_TypedReference__mode t E_ReferenceMode__exactRevision) (C_TypedReference__namespace t (recordNamespaceOf r)) (C_TypedReference__kind t (recordKindOf r)) (C_TypedReference__logicalId t (recordLogicalOf r)) (C_TypedReference__revisionId t (recordEditionOf r))))');
extraDefs.push('(define-fun logicalMatch ((t S_TypedReference) (r CatalogRecord)) Bool (and (C_TypedReference__mode t E_ReferenceMode__logicalAtBaseline) (C_TypedReference__namespace t (recordNamespaceOf r)) (C_TypedReference__kind t (recordKindOf r)) (C_TypedReference__logicalId t (recordLogicalOf r)) (C_TypedReference__baseline t '+id('Baseline')+') (C_TypedReference__partition t (recordScope r)) (C_TypedReference__validAt t '+id('Instant')+') (C_TypedReference__knownAt t '+id('Instant')+') (frameActive r)))');
extraDefs.push('(define-fun resolvesInternal ((t S_TypedReference) (r CatalogRecord)) Bool (or (exactMatch t r) (logicalMatch t r)))');
add('Identity.recordKindExact','C01/C28','(forall ((r CatalogRecord) (s CatalogRecord)) (=> (and (= (recordNamespaceOf r) (recordNamespaceOf s)) (= (recordKindOf r) (recordKindOf s)) (= (recordLogicalOf r) (recordLogicalOf s)) (= (recordEditionOf r) (recordEditionOf s))) (= r s)))');
add('Identity.activeUnique','C34','(forall ((r CatalogRecord) (s CatalogRecord)) (=> (and (frameActive r) (frameActive s) (= (recordScope r) (recordScope s)) (= (recordNamespaceOf r) (recordNamespaceOf s)) (= (recordKindOf r) (recordKindOf s)) (= (recordLogicalOf r) (recordLogicalOf s))) (= r s)))');
add('Reference.internalResolution','C04/C28/C34','(forall ((t S_TypedReference)) (ite (C_TypedReference__mode t E_ReferenceMode__externalQualified) (forall ((r CatalogRecord)) (not (resolvesInternal t r))) (exists ((r CatalogRecord)) (and (resolvesInternal t r) (forall ((s CatalogRecord)) (=> (resolvesInternal t s) (= r s)))))))');
add('Reference.historicalExact','C20/C34','(and (resolvesInternal '+id('TypedReference',5)+' '+key('Namespace',id('Namespace',1))+') (not (frameActive '+key('Namespace',id('Namespace',1))+')) (not (resolvesInternal '+id('TypedReference',5)+' '+key('Namespace',id('Namespace',0))+')))');
add('Reference.logicalSelected','C34','(resolvesInternal '+id('TypedReference',1)+' '+key('Instance',id('Instance'))+')');
for(const p of direct.filter(p=>p[5]!=='exact revision')){
 const f=fMap.get(fieldSymbol(p));
 if(f.alternatives.length!==1)throw Error('logical union');
 add(p[0]+'.logicalSelection','C20/C34','(forall ((x '+sym[f.source]+') (y '+sym[f.alternatives[0]]+')) (=> (and (App_'+f.symbol+' x) ('+f.symbol+' x y)) (frameActive '+key(f.alternatives[0],'y')+')))');
}
// Twelve dynamic slots have independently fixed target-kind expectations for this
// profile. Two of them also derive actual participant/subject type from catalogue fields.
for(const p of dyn){
 const f=fMap.get(fieldSymbol(p)), target=byX(refTargets[dynamicTarget[p[0]]].target).n;
 const tgt=key(target,'y');
 add(p[0]+'.exactResolvedTarget','C04/C20/C36','(forall ((x '+sym[f.source]+') (t S_TypedReference)) (=> (and (App_'+f.symbol+' x) ('+f.symbol+' x t)) (and (C_TypedReference__mode t E_ReferenceMode__exactRevision) (exists ((y '+sym[target]+')) (and (resolvesInternal t '+tgt+') (scopePermitted (recordScope '+key(f.source,'x')+') (recordScope '+tgt+')))))))');
}
add('RoleBinding.participantConforms','C06/C21','(forall ((b S_RoleBinding) (d S_RoleDefinition) (t S_TypedReference) (i S_Instance) (ty S_TypeDefinition)) (=> (and (R_RoleBinding__role b d) (R_RoleBinding__participant b t) (resolvesInternal t (RK_Instance i)) (R_RoleDefinition__participantType d ty)) (R_Instance__type i ty)))');
add('RoleDefinition.referenceTarget','C20','(forall ((d S_RoleDefinition) (r S_ReferenceContract) (t S_TypeDefinition)) (=> (and (R_RoleDefinition__referenceContract d r) (R_RoleDefinition__participantType d t)) (and (R_ReferenceContract__target r t) (R_ReferenceContract__mode r E_ReferenceMode__exactRevision))))');
add('Snapshot.subjectConforms','C07/C21','(forall ((s S_StateSnapshot) (m S_StateMachine) (t S_TypedReference) (i S_Instance) (ty S_TypeDefinition)) (=> (and (R_StateSnapshot__machine s m) (R_StateSnapshot__subject s t) (resolvesInternal t (RK_Instance i)) (R_StateMachine__subjectType m ty)) (R_Instance__type i ty)))');
add('Projection.exactSourceEdition','C14/C26','(forall ((p S_Projection) (t S_TypedReference) (r S_Revision) (x CatalogRecord)) (=> (and (R_Projection__source p t) (R_Projection__sourceRevision p r) (resolvesInternal t x)) (and (R_Revision__subjectId r (recordLogicalOf x)) (R_Revision__edition r (recordEditionOf x)) (R_Revision__kind r (recordKindOf x)))))');

// Mathematical operator denotation over actual catalogue slot predicates.
const logicalDefs=[
 '(define-fun classicalTruth ((b S_Boolean)) Bool (= b '+b1+'))',
 '(define-fun classicalValue ((b Bool)) S_Boolean (ite b '+b1+' '+b0+'))',
 '(define-fun positiveBit ((s S_LogicalSupport)) Bool (C_LogicalSupport__positive s '+b1+'))',
 '(define-fun negativeBit ((s S_LogicalSupport)) Bool (C_LogicalSupport__negative s '+b1+'))',
 '(define-fun supportPair ((p Bool) (n Bool)) S_LogicalSupport (ite p (ite n '+supportNodes[3]+' '+supportNodes[1]+') (ite n '+supportNodes[2]+' '+supportNodes[0]+')))',
 '(define-fun supportNeg ((s S_LogicalSupport)) S_LogicalSupport (supportPair (negativeBit s) (positiveBit s)))',
 '(define-fun supportConj ((x S_LogicalSupport) (y S_LogicalSupport)) S_LogicalSupport (supportPair (and (positiveBit x) (positiveBit y)) (or (negativeBit x) (negativeBit y))))',
 '(define-fun supportDisj ((x S_LogicalSupport) (y S_LogicalSupport)) S_LogicalSupport (supportPair (or (positiveBit x) (positiveBit y)) (and (negativeBit x) (negativeBit y))))',
 '(define-fun supportKnowledgeLE ((x S_LogicalSupport) (y S_LogicalSupport)) Bool (and (=> (positiveBit x) (positiveBit y)) (=> (negativeBit x) (negativeBit y))))',
 '(define-fun supportMerge ((x S_LogicalSupport) (y S_LogicalSupport)) S_LogicalSupport (supportPair (or (positiveBit x) (positiveBit y)) (or (negativeBit x) (negativeBit y))))',
 '(define-fun supportNotation ((s S_LogicalSupport)) S_TruthSupport (ite (positiveBit s) (ite (negativeBit s) E_TruthSupport__conflict E_TruthSupport__true) (ite (negativeBit s) E_TruthSupport__false E_TruthSupport__unknown)))',
 '(define-fun liftBoolean ((b S_Boolean)) S_LogicalSupport (supportPair (classicalTruth b) (not (classicalTruth b))))',
 '(define-fun supportValue ((s S_LogicalSupport)) S_Value '+choose(supportNodes.map((x,i)=>[x,supportValues[i]]),'s',supportValues[0])+')',
 '(define-fun supportQuery ((complete Bool) (p Bool) (n Bool)) S_Value (ite complete (supportValue (supportPair p n)) '+nonknownValues.unknown+'))',
 '(define-fun supportQualifies ((s S_LogicalSupport)) Bool (and (positiveBit s) (not (negativeBit s))))',
 '(define-fun knownSupport ((v S_Value) (s S_LogicalSupport)) Bool (and (C_Value__status v E_ValueStatus__known) (C_Value__domain v '+di('logicalSupport')+') (C_Value__payload v (U_C_Value__payload_'+supportPayloadIndex+' s))))',
 '(define-fun valueQualifies ((v S_Value)) Bool (exists ((s S_LogicalSupport)) (and (knownSupport v s) (supportQualifies s))))'
];
extraDefs.push(...logicalDefs);
const logicalAxioms=[
 ['Boolean.twoValues','C18','(and (not (= '+b0+' '+b1+')) (forall ((b S_Boolean)) (or (= b '+b0+') (= b '+b1+'))))'],
 ['Support.pairInverse','C18','(forall ((p Bool) (n Bool)) (and (= (positiveBit (supportPair p n)) p) (= (negativeBit (supportPair p n)) n)))'],
 ['Support.extensionalIdentity','C18/C27','(forall ((x S_LogicalSupport) (y S_LogicalSupport)) (= (= x y) (and (= (positiveBit x) (positiveBit y)) (= (negativeBit x) (negativeBit y)))))'],
 ['Support.valueBinding','C18/C31','(forall ((s S_LogicalSupport)) (knownSupport (supportValue s) s))'],
 ['Support.not','C18','(forall ((s S_LogicalSupport)) (and (= (positiveBit (supportNeg s)) (negativeBit s)) (= (negativeBit (supportNeg s)) (positiveBit s)) (= (supportNeg (supportNeg s)) s)))'],
 ['Support.and','C18','(forall ((x S_LogicalSupport) (y S_LogicalSupport)) (and (= (positiveBit (supportConj x y)) (and (positiveBit x) (positiveBit y))) (= (negativeBit (supportConj x y)) (or (negativeBit x) (negativeBit y)))))'],
 ['Support.or','C18','(forall ((x S_LogicalSupport) (y S_LogicalSupport)) (and (= (positiveBit (supportDisj x y)) (or (positiveBit x) (positiveBit y))) (= (negativeBit (supportDisj x y)) (and (negativeBit x) (negativeBit y)))))'],
 ['Support.join','C18/C40','(forall ((x S_LogicalSupport) (y S_LogicalSupport)) (and (supportKnowledgeLE x (supportMerge x y)) (supportKnowledgeLE y (supportMerge x y))))'],
 ['Support.liftKnown','C18','(forall ((b S_Boolean)) (and (= (positiveBit (liftBoolean b)) (classicalTruth b)) (= (negativeBit (liftBoolean b)) (not (classicalTruth b)))))'],
 ['Support.completeQuery','C18/C31','(forall ((p Bool) (n Bool)) (knownSupport (supportQuery true p n) (supportPair p n)))'],
 ['Support.incompleteQuery','C18/C31','(forall ((p Bool) (n Bool)) (and (C_Value__status (supportQuery false p n) E_ValueStatus__unknown) (forall ((s S_LogicalSupport)) (not (knownSupport (supportQuery false p n) s)))))'],
 ['Support.unknownNotFalse','C18/C31','(and (not (= (supportQuery true false false) (supportQuery false false false))) (not (= (supportQuery true false false) (supportQuery true false true))) (not (= (supportQuery true false false) '+boolValues[0]+')) (not (= (supportQuery true false true) '+boolValues[0]+')))'],
 ['Support.conflictNotFalse','C18','(and (not (= (supportQuery true true true) (supportQuery true false true))) (= (supportNotation (supportPair true true)) E_TruthSupport__conflict) (not (valueQualifies (supportQuery true true true))))'],
 ['Support.qualifiesExact','C18/C31','(forall ((v S_Value)) (= (valueQualifies v) (knownSupport v (supportPair true false))))'],
 ['Support.nonknownBlocks','C18/C31','(forall ((v S_Value)) (=> (not (C_Value__status v E_ValueStatus__known)) (not (valueQualifies v))))'],
 ['Support.distinctDispositions','C03/C18','(distinct '+[...Object.values(nonknownValues),...supportValues,...boolValues].join(' ')+')']
];
for(const [id,contract,body] of logicalAxioms)add(id,contract,body);

// Generate occurrence semantics from the independent ordered/multiplicity
// tables. Relation support is an existential projection, NOT a count.
extraDefs.push('(define-fun integerMeaning ((v S_Integer)) Int '+choose(domains.Integer.map((x,i)=>[x,String(i)]),'v','0')+')');
for(const n of orderedNames){
 const f=fMap.get(n),src=sym[f.source],dst=f.alternatives.length===1?sym[f.alternatives[0]]:'U_'+n,tab=occurrenceTables[n],len='Len_'+n,occ='Occ_'+n;
 extraDefs.push('(define-fun '+len+' ((x '+src+')) Int '+choose(Object.entries(tab).map(([x,vs])=>[x,String(vs.length)]),'x','0')+')');
 extraDefs.push('(define-fun '+occ+' ((x '+src+') (i Int) (y '+dst+')) Bool '+ors(Object.entries(tab).flatMap(([x,vs])=>vs.map((v,j)=>ands(['(= x '+x+')','(= i '+j+')','(= y '+v+')']))))+')');
 add(n+'.occSupport','C05/C27/C28/C46','(forall ((x '+src+') (y '+dst+')) (= ('+n+' x y) (exists ((i Int)) ('+occ+' x i y))))');
 add(n+'.occIndex','C05/C27/C28/C46','(forall ((x '+src+') (i Int)) (= (and (<= 0 i) (< i ('+len+' x))) (exists ((y '+dst+')) (and ('+occ+' x i y) (forall ((z '+dst+')) (=> ('+occ+' x i z) (= y z)))))))');
 add(n+'.occBounds','C05','(forall ((x '+src+')) (=> (App_'+n+' x) (and (<= '+f.forward.min+' ('+len+' x)) '+(f.forward.max===null?'true':'(<= ('+len+' x) '+f.forward.max+')')+')))');
}
extraDefs.push('(define-fun integerValue ((v S_Value) (i S_Integer)) Bool (and (C_Value__domain v '+di('integer')+') (C_Value__status v E_ValueStatus__known) (C_Value__payload v (U_C_Value__payload_'+integerPayloadIndex+' i))))');
extraDefs.push('(define-fun knownIntegerEq ((a S_Value) (b S_Value)) Bool (exists ((i S_Integer) (j S_Integer)) (and (integerValue a i) (integerValue b j) (= (integerMeaning i) (integerMeaning j)))))');
const oc='Occ_C_ValueSequence__items', fl='Len_C_FeatureValue__occurrences',fo='Occ_C_FeatureValue__occurrences';
add('Sequence.typedElements','C28/C32','(forall ((v S_Value) (d S_ValueDomain) (q S_ValueSequence) (i Int) (x S_Value) (e S_ValueDomain)) (=> (and (C_Value__domain v d) (C_Value__payload v (U_C_Value__payload_'+p.alternatives.indexOf('ValueSequence')+' q)) ('+oc+' q i x) (R_ValueDomain__elementDomain d e)) (C_Value__domain x e)))');
add('Sequence.setKnownDistinct','C28/C32','(forall ((q S_ValueSequence) (i Int) (j Int) (a S_Value) (b S_Value)) (=> (and (C_ValueSequence__kind q E_CollectionKind__set) ('+oc+' q i a) ('+oc+' q j b) (distinct i j)) (and (C_Value__status a E_ValueStatus__known) (C_Value__status b E_ValueStatus__known) (not (knownIntegerEq a b)))))');
add('Sequence.bagRepeatedOccurrence','C28/C32','(and (= (Len_C_ValueSequence__items '+id('ValueSequence',2)+') 3) ('+oc+' '+id('ValueSequence',2)+' 0 '+intZero+') ('+oc+' '+id('ValueSequence',2)+' 1 '+intZero+'))');
add('Bound.exactTag','C05','(forall ((b S_Bound)) (= (C_Bound__kind b E_BoundKind__finite) (exists ((i S_Integer)) (and (C_Bound__maximum b i) (>= (integerMeaning i) 0)))))');
add('Feature.scalarMax','C41','(forall ((a S_AttributeDefinition) (b S_Bound)) (=> (and (R_AttributeDefinition__representation a E_FeatureRepresentation__scalar) (R_AttributeDefinition__max a b)) (and (C_Bound__kind b E_BoundKind__finite) (exists ((i S_Integer)) (and (C_Bound__maximum b i) (<= (integerMeaning i) 1))))))');
add('Feature.occurrenceDomains','C32/C41','(forall ((a S_AttributeDefinition) (e S_ValueDomain) (o S_ValueDomain)) (=> (and (R_AttributeDefinition__domain a e) (R_AttributeDefinition__occurrenceDomain a o)) (and (=> (R_AttributeDefinition__representation a E_FeatureRepresentation__scalar) (= e o)) '+ands(['list','set','bag'].map(v=>'(=> (R_AttributeDefinition__representation a E_FeatureRepresentation__'+v+') (and (R_ValueDomain__sort o E_ValueSort__'+v+') (R_ValueDomain__elementDomain o e)))'))+')))');
add('Feature.typedOccurrences','C03/C32','(forall ((f S_FeatureValue) (a S_AttributeDefinition) (i Int) (v S_Value) (d S_ValueDomain)) (=> (and (C_FeatureValue__feature f a) ('+fo+' f i v) (R_AttributeDefinition__domain a d)) (C_Value__domain v d)))');
add('Feature.knownPopulationBounds','C05/C32','(forall ((f S_FeatureValue) (a S_AttributeDefinition) (lo S_Integer) (b S_Bound)) (=> (and (C_FeatureValue__populationStatus f E_ValueStatus__known) (C_FeatureValue__feature f a) (R_AttributeDefinition__min a lo) (R_AttributeDefinition__max a b)) (and (<= (integerMeaning lo) ('+fl+' f)) (forall ((hi S_Integer)) (=> (C_Bound__maximum b hi) (<= ('+fl+' f) (integerMeaning hi)))))))');
add('Feature.distinctKnown','C28/C41','(forall ((f S_FeatureValue) (a S_AttributeDefinition) (i Int) (j Int) (v S_Value) (w S_Value)) (=> (and (C_FeatureValue__feature f a) (R_AttributeDefinition__distinct a '+b1+') ('+fo+' f i v) ('+fo+' f j w) (distinct i j)) (and (C_Value__status v E_ValueStatus__known) (C_Value__status w E_ValueStatus__known) (not (knownIntegerEq v w)))))');
extraDefs.push('(define-fun featureBoundsEstablished ((f S_FeatureValue)) Bool (C_FeatureValue__populationStatus f E_ValueStatus__known))');
add('Feature.incompleteNotEstablished','C28/C32','(forall ((f S_FeatureValue)) (=> (not (C_FeatureValue__populationStatus f E_ValueStatus__known)) (not (featureBoundsEstablished f))))');
extraDefs.push('(declare-datatypes () ((AccessResult accessAbsent accessUnknown (accessScalar (scalarVal S_Value)) (accessCollection (collectionRep S_FeatureRepresentation) (collectionCount Int)))))');
extraDefs.push('(define-fun featureAccess ((f S_FeatureValue)) AccessResult (ite (not (featureBoundsEstablished f)) accessUnknown (ite (exists ((a S_AttributeDefinition)) (and (C_FeatureValue__feature f a) (R_AttributeDefinition__representation a E_FeatureRepresentation__scalar))) (ite (= ('+fl+' f) 0) accessAbsent (accessScalar '+choose(Object.entries(occurrenceTables.C_FeatureValue__occurrences).filter(([x,vs])=>vs.length).map(([x,vs])=>[x,vs[0]]),'f',intZero)+')) (accessCollection '+choose(featureOwners.map((j,i)=>[id('FeatureValue',i),en('FeatureRepresentation',featureRep[j])]),'f',en('FeatureRepresentation','list'))+' ('+fl+' f)))))');
add('Feature.accessZeroScalar','C41','(= (featureAccess '+id('FeatureValue',0)+') accessAbsent)');
add('Feature.accessZeroList','C41','(= (featureAccess '+id('FeatureValue',4)+') (accessCollection E_FeatureRepresentation__list 0))');
add('Feature.accessScalarValue','C41','(= (featureAccess '+id('FeatureValue',1)+') (accessScalar '+intZero+'))');
add('Feature.accessUnknown','C41','(= (featureAccess '+id('FeatureValue',5)+') accessUnknown)');
add('Feature.accessNarrowedList','C41','(and (R_AttributeDefinition__representation '+id('AttributeDefinition',1)+' E_FeatureRepresentation__list) (R_AttributeDefinition__max '+id('AttributeDefinition',1)+' '+id('Bound',0)+') (= (featureAccess '+id('FeatureValue',4)+') (accessCollection E_FeatureRepresentation__list 0)))');

const old=[],definitions=[];
const baseLines=sig.split('\n');
function specialize(model){
 const defs=[];let n=0;
 for(const line of baseLines){let x;
  if((x=/^\(declare-sort (\S+) 0\)$/.exec(line))){const s=m.sorts.find(t=>t.symbol===x[1]);defs.push('(declare-datatypes () (('+x[1]+' '+domains[s.name].join(' ')+')))')}
  else if((x=/^\(declare-fun ((?:App_|Anchor_)(\S+)) \((\S+)\) Bool\)$/.exec(line))){
   const r=model.get(x[2]);if(!r)throw Error(line);const s=field(x[2]),active=r.app,body=x[1].startsWith('Anchor_')?(r.anchor===undefined?'true':eqs('x',r.anchor)):active.length===domains[s.source].length?'true':eqs('x',active);
   defs.push('(define-fun '+x[1]+' ((x '+x[3]+')) Bool '+body+')')
  } else if((x=/^\(declare-fun (\S+) \((\S+) (\S+)\) Bool\)$/.exec(line))){
   const r=model.get(x[1]);if(!r)throw Error(line);const terms=r.edges.map(([a,b])=>'(and (= x '+a+') (= y '+b+'))'),body=terms.length===0?'false':terms.length===1?terms[0]:'(or '+terms.join(' ')+')';
   defs.push('(define-fun '+x[1]+' ((x '+x[2]+') (y '+x[3]+')) Bool '+body+')');n++
  }else if(line.startsWith('(declare-datatypes '))defs.push(line);
  else if(line.startsWith('(assert ')||line.startsWith(';')||!line.trim())continue;
  else throw Error(line);
 }
 if(n!==m.stats.relationSymbols)throw Error('incomplete specialization');return defs.join('\n')+'\n'+extraDefs.join('\n')+'\n'
}
for(const line of baseLines)if(line.startsWith('(assert '))old.push(line.slice(8,-1));
if(old.length!==1404)throw Error('original axiom count');
const forms=[...old,...ax.map(x=>x.body)],body=specialize(rows),asserts=xs=>xs.map(x=>'(assert '+x+')').join('\n')+'\n';
writeFileSync(out+'/variant.sat.smt2',body+asserts(forms)+'(check-sat)\n');
writeFileSync(out+'/variant.counterexample.smt2',body+'(assert (not (and '+forms.join('\n')+')))\n(check-sat)\n');
const mutations=[
 ['lostBagSupport','C_ValueSequence__items',r=>r.edges=r.edges.filter(([x,y])=>!(x===id('ValueSequence',2)&&y===intZero))],
 ['wrongSequenceDomain','C_Value__domain',r=>r.edges=r.edges.map(([x,y])=>[x,x===intOne?di('boolean'):y])],
 ['unknownDistinctKey','C_Value__status',r=>r.edges=r.edges.map(([x,y])=>[x,x===intOne?en('ValueStatus','unknown'):y])],
 ['scalarUnbounded','R_AttributeDefinition__max',r=>r.edges[0][1]=id('Bound',1)],
 ['narrowedListScalar','R_AttributeDefinition__representation',r=>r.edges[1][1]=en('FeatureRepresentation','scalar')],
 ['unknownPopulationDeclaredKnown','C_FeatureValue__populationStatus',r=>r.edges[5][1]=en('ValueStatus','known')],
 ['wrongFeatureOccurrenceDomain','R_AttributeDefinition__occurrenceDomain',r=>r.edges[1][1]=di('integer')],
 ['supportCollapsedPair','C_LogicalSupport__negative',r=>r.edges[3][1]=b0],
 ['knownSupportMissingPayload','C_Value__payload',r=>r.edges=r.edges.filter(e=>e[0]!==supportValues[3])],
 ['conflictTagUnknown','C_Value__status',r=>r.edges=r.edges.map(([x,y])=>[x,x===supportValues[3]?en('ValueStatus','unknown'):y])],
 ['unknownFalsePayload','C_Value__payload',r=>r.edges.push([nonknownValues.unknown,valuePayload(b0,boolPayloadIndex)])],
 ['unknownExactRevision','C_TypedReference__revisionId',r=>r.edges=r.edges.map(([x,y])=>[x,x===id('TypedReference',0)?id('Identifier',1):y])],
 ['wrongLogicalPartition','C_TypedReference__partition',r=>r.edges[0][1]=id('Scope',1)],
 ['wrongDynamicRoleTarget','R_RoleBinding__participant',r=>r.edges[0][1]=id('TypedReference',3)],
 ['wrongDynamicEvidenceMode','R_Evidence__subjects',r=>r.edges[0][1]=id('TypedReference',2)],
 ['wrongProjectionEdition','R_Revision__edition',r=>r.edges[0][1]=ids[id('Artifact')].edition],
 ['wrongStateDimension','R_StateDimension__initial',r=>r.edges=[]],
 ['wrongReceiptState','R_Attempt__state',r=>r.edges[0][1]=en('AttemptState','uncertain')],
 ['missingCrossScope','R_ScopeAccess__target',r=>r.edges[0][1]=id('Scope',0)],
 ['inactiveInverseAnchor','R_Term__namespace',r=>r.anchor.push(id('Namespace',1))],
 ['omittedControlSubject','R_AdmissionProfile__requiredSubjects',r=>r.edges=r.edges.filter(e=>e[1]!==ctlKey)],
 ['wrongControlKey','R_ControlCoverage__subjectKey',r=>r.edges[0][1]=reqKey],
 ['missingCriterionCoverage','R_CriterionCoverage__specification',r=>r.edges=[]],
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
const result={scope:'E54 plus exact finite indexed occurrence tables for all record lists and selected composite ordered/multiplicity slots. Integer interpretation is 0,1,2 and selected feature/value witnesses, not arbitrary domain predicates or inheritance. Feature access collection result is only representation and count, not full payload; unknown occurrence equality outside selected integer domain remains open. E51 refined with actual two-element classical Boolean and four-element logical-support semantics and selected total operator denotations, exact typed known and nonknown value witnesses. General finite quantification, full AST, and primitive interpretation outside Boolean/LogicalSupport remain open. E40/E46 plus exact finite record identity interpretation, all 367 reference-policy slots (355 direct/12 dynamic), scope, ownership, selected assurance inventory and actual TypedReference resolution. Exact reference target-kind allowances for most dynamic slots are independently stipulated profile inputs; arbitrary domain predicates, subtype conformance and full Envelope/Revision correspondence remain open. Independent external scope permission observations and finite trusted populations are assumptions. General normative applicability, logical reference resolution, exact envelope mapping, dynamic TypedReference policies, and arbitrary selected frames remain open. Exact E40 slot symbols with selected tagged-shape refinements. Primitive payload values, reference resolution, Boolean abstract flags, nested equality, occurrence ordering/multiplicity, domain predicates, full temporal ownership/anchor conditions and other contracts remain uninterpreted. All non-selected applicability and anchors still active. The finite witness is not normative whole-model SAT.',stats:{baseSorts:m.sorts.length,carrierElements:Object.values(counts).reduce((a,b)=>a+b,0),recordElements:m.sorts.filter(x=>x.kind==='record').reduce((a,x)=>a+counts[x.name],0),originalAxioms:old.length,additionalAxioms:ax.length,referenceModes:modes.length,pathKinds:paths.length,valueSorts:vs.length,statuses:statuses.length,slotRelations:rows.size,directPolicies:direct.length,ownerPolicies:ownerPolicies.length,dynamicPolicies:dyn.length,logicalPolicies:direct.filter(p=>p[5]!=='exact revision').length,recordKindCarriers:counts.RecordKind,booleanCarriers:counts.Boolean,supportCarriers:counts.LogicalSupport,logicalAxioms:logicalAxioms.length,indexedSlots:orderedNames.length,occurrences:Object.values(occurrenceTables).reduce((n,t)=>n+Object.values(t).reduce((a,x)=>a+x.length,0),0),mutants:mutations.length},counts,axioms:ax,queries:[['variant.sat.smt2','sat'],['variant.counterexample.smt2','unsat'],...mutations.map(([n])=>[n+'.smt2','unsat'])]};
writeFileSync(out+'/variant-manifest.json',JSON.stringify(result,null,2)+'\n');console.log(JSON.stringify(result.stats));

// Export exact mathematical tables used by the E63 solver generator.
 // No definition in the original generator has been changed.
 const exportModel={
   candidateBlob:'5536de6da12f7cb0d86d8ce1dbf2e33ea11dd3e0',
   e63SourceBlob:'215766ff610cdf0937a1394b69d72120ad47e90c',
   domains,
   occurrenceTables,
   integerValues:Object.fromEntries(domains.Integer.map((x,i)=>[x,i])),
   booleanValues:{[b0]:false,[b1]:true},
   slots:Object.fromEntries([...rows].map(([name,r])=>[name,{
     edges:r.edges,app:r.app,
     ...(fMap.get(name).inverse?{anchor:r.anchor??fMap.get(name).alternatives.flatMap((n,j)=>domains[n].map(x=>fMap.get(name).alternatives.length===1?x:'(U_'+name+'_'+j+' '+x+')'))}:{})
   }])),
   records:allKeys.map(z=>({kind:z.n,carrier:z.x,tag:z.k,namespace:ids[z.x].ns,logical:ids[z.x].logical,edition:ids[z.x].edition,
     scope:scope(z.x),member:active(z.x),seq:1,recorded:1,start:0,end:active(z.x)?10:2,rank:ranks[z.n]})),
   frame:{watermark:2,knownAt:2,validAt:2,baseline:id('Baseline'),instant:id('Instant')},
   trusted:{scopeAccessObserved:[...domains.ScopeAccess],subjects:[[id('AdmissionProfile'),reqKey],[id('AdmissionProfile'),ctlKey]],
      specs:[[id('AdmissionClaim'),id('CriterionSpecification')]]},
   references:refTargets.map((r,i)=>({carrier:id('TypedReference',i),mode:r.mode,expectedCarrier:r.target})),
   dynamicExpected:dynamicTarget,
   recordKinds:Object.fromEntries(recordNames.map(n=>[n,kindId(n)]))
 };
 writeFileSync(out+'/model-witness.json',JSON.stringify(exportModel,null,2)+'\n');
