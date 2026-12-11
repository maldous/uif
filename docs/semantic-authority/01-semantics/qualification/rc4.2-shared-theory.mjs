// RC4.2 single finite shared theory; Node 18+.
import {readFileSync} from 'node:fs';
function qualify(c){
 const canon=x=>x===null||typeof x!=="object"?JSON.stringify(x):Array.isArray(x)?"["+x.map(canon).join(",")+"]":"{"+Object.keys(x).sort().map(k=>JSON.stringify(k)+":"+canon(x[k])).join(",")+"}",eq=(a,b)=>canon(a)===canon(b);
 const E=n=>c.enumerations.filter(x=>x.name===n).map(x=>x.value);
 if(E("DisclosureFacet").length!==9||!eq(E("TypeKind"),["entity","relation","value","interface"]))throw Error("unexpected catalogue vocabulary");
 // One fixed finite signature. Worlds assign base functions only, never derived pass/permit/coverage predicates.
 const signature={
  Namespace:["N"],Partition:["P","Q"],RecordKind:["Instance","Assessment"],LogicalId:["person"],RevisionId:["r1","r2"],Type:["Person"],Feature:["score"],Value:[0,1],Instant:[1,2,3],Sequence:[1,2],Principal:["observer","assessor","prior"],Action:["read","admit"],PolicyEffect:["permit","deny"],Applicability:["true","false","unknown"],Support:[0,1,2,3],Facet:["existence","payload"],Claim:["quality"],Criterion:["scoreIsOne"],Decision:["pass","fail","unknown","conflict"],Mode:["seed","evolution"]};
 const domains={
  firstValue:[0,1],secondValue:[0,1],watermark:[1,2],knownAt:[1,2],validAt:[1,2,3],partition:["P","Q"],
  grantRead:[false,true],grantAdmit:[false,true],policyEffect:["permit","deny"],policyApplicability:["true","false","unknown"],policyComplete:[false,true],
  evidenceIndependent:[false,true],evidenceVerified:[false,true],coverageSubmitted:["exact","missing"],mode:["seed","evolution"],priorTrusted:[false,true],seedTrusted:[false,true],
  releaseExistence:[false,true],releasePayload:[false,true]
 };
 // History is derived from world base values and independently fixed journal metadata. Exact logical identity is shared by revisions.
 const subject={namespace:"N",kind:"Instance",logicalId:"person"};
 const exact=(r)=>[subject.namespace,subject.kind,subject.logicalId,r];
 const eligible=(r,w)=>r.seq<=w.watermark&&r.recordedAt<=w.knownAt;
 function history(w){return [
  {id:exact("r1"),type:"Person",partition:"P",seq:1,recordedAt:1,valid:[1,4],value:w.firstValue,supersedes:null},
  {id:exact("r2"),type:"Person",partition:"P",seq:2,recordedAt:1,valid:[2,3],value:w.secondValue,supersedes:exact("r1"),boundary:2}
 ]}
 function select(w){
  const visible=history(w).filter(r=>eligible(r,w));
  const suppressed=visible.filter(r=>r.supersedes&&r.boundary<=w.validAt).map(r=>r.supersedes);
  const active=visible.filter(r=>r.partition===w.partition&&r.valid[0]<=w.validAt&&w.validAt<r.valid[1]&&!suppressed.some(s=>eq(s,r.id)));
  if(active.length>1)throw Error("ambiguous selection in finite history");
  return {visible,active:active[0]??null};
 }
 function policy(w){return !w.policyComplete||w.policyApplicability==="unknown"?"indeterminate":w.policyApplicability==="false"?"notApplicable":w.policyEffect}
 function grant(w,action){return (action==="read"?w.grantRead:w.grantAdmit)&&policy(w)==="permit"}
 function support(s){return s.active===null?{status:"known",bits:0}:{status:"known",bits:s.active.value===1?1:2}}
 // Exact determination derived from the very selected revision. No asserted assessment pass field.
 function assessment(w,s){
  if(!s.active||!w.evidenceIndependent||!w.evidenceVerified)return {status:"unknown",subject:s.active?.id??null,criterion:"scoreIsOne"};
  return {status:s.active.value===1?"pass":"fail",subject:s.active.id,criterion:"scoreIsOne"}
 }
 function requiredPopulation(w,s){return s.active?[["quality","scoreIsOne",w.partition,s.active.id,w.validAt,w.knownAt,w.watermark]]:[]}
 function coverage(w,s,a){
  const expected=requiredPopulation(w,s),submitted=w.coverageSubmitted==="exact"?expected:[];
  return {expected,submitted,pass:expected.length===1&&eq(expected,submitted)&&a.status==="pass"&&eq(a.subject,s.active.id)&&a.criterion==="scoreIsOne"}
 }
 function acceptance(w,s,cv){
  const trust=w.mode==="seed"?w.seedTrusted&&!w.priorTrusted:w.priorTrusted&&!w.seedTrusted;
  return !!s.active&&cv.pass&&grant(w,"admit")&&trust
 }
 // Internal projection preserves all exact identity/view/typed-value information in this finite model.
 // It is not the observer projection. The inverse is independently implemented below.
 function project(s,w){
  const rows=s.visible.map(r=>[...r.id,r.type,r.partition,r.seq,r.recordedAt,r.valid[0],r.valid[1],r.value,r.supersedes,r.boundary??null]);
  return [w.partition,w.watermark,w.knownAt,w.validAt,rows,s.active?.id??null];
 }
 function inverse(p){
  const [partition,watermark,knownAt,validAt,rows,activeId]=p;
  const visible=rows.map(([namespace,kind,logicalId,revisionId,type,partition,seq,recordedAt,start,end,value,supersedes,boundary])=>({id:[namespace,kind,logicalId,revisionId],type,partition,seq,recordedAt,valid:[start,end],value,supersedes,...(boundary===null?{}:{boundary})}));
  const active=visible.find(r=>eq(r.id,activeId))??null;
  return {frame:{partition,watermark,knownAt,validAt},selection:{visible,active}}
 }
 // Observer interface: fixed request slot, externally pinned release policy, no implicit release from internal truth.
 function observe(w,s){
  const read=grant(w,"read"),exist=read&&w.releaseExistence,payload=exist&&w.releasePayload;
  return {existence:exist?{status:"known",value:!!s.active}:{status:"withheld"},payload:!payload?{status:"withheld"}:s.active?{status:"known",value:s.active.value}:{status:"absent"}}
 }
 function lowKey(w,s){
  // Public evaluation frame and independently fixed release conditions are held constant across comparisons.
  const key=[w.partition,w.watermark,w.knownAt,w.validAt,w.grantRead,w.policyEffect,w.policyApplicability,w.policyComplete,w.releaseExistence,w.releasePayload];
  if(grant(w,"read")&&w.releaseExistence){key.push(!!s.active);if(w.releasePayload&&s.active)key.push(s.active.value)}
  return canon(key)
 }
 function derive(w){const s=select(w),a=assessment(w,s),cv=coverage(w,s,a);return {s,a,cv,policy:policy(w),sup:support(s),accepted:acceptance(w,s,cv),projection:project(s,w),observation:observe(w,s)}}
 // Each theorem has an independently stated premise and conclusion. Exhaustive search retains first premise model and first countermodel.
 const obligations=[
  ["F01",["C01","C26","C34"],"distinct revision identity","true",(w,d)=>true,(w,d)=>!eq(history(w)[0].id,history(w)[1].id)],
  ["F02",["C15","C44"],"equal-time later revision invisible under watermark one","watermark=1",(w,d)=>w.watermark===1,(w,d)=>!d.s.visible.some(r=>r.seq===2)],
  ["F03",["C24","C50"],"no predecessor resurrection after visible replacement expires","watermark=2 and validAt=3",(w,d)=>w.watermark===2&&w.validAt===3,(w,d)=>d.s.active===null],
  ["F04",["C34","C04"],"partition cannot resolve other partition","partition=Q",(w,d)=>w.partition==="Q",(w,d)=>d.s.active===null],
  ["F05",["C18","C31"],"absence of selected fact is known zero support, not false","no active selection",(w,d)=>!d.s.active,(w,d)=>eq(d.sup,{status:"known",bits:0})],
  ["F06",["C09","C17","C45"],"passing coverage entails nonempty exact selected criterion and current verified independent evidence","coverage pass",(w,d)=>d.cv.pass,(w,d)=>d.cv.expected.length===1&&eq(d.cv.expected,d.cv.submitted)&&w.evidenceIndependent&&w.evidenceVerified&&d.s.active?.value===1],
  ["F07",["C09","C45"],"missing exact criterion cannot pass","submitted missing",(w,d)=>w.coverageSubmitted==="missing",(w,d)=>!d.cv.pass],
  ["F08",["C13","C17","C37"],"evolution acceptance requires prior trust and forbids seed bypass","accepted evolution",(w,d)=>d.accepted&&w.mode==="evolution",(w,d)=>w.priorTrusted&&!w.seedTrusted],
  ["F09",["C13","C17"],"initial acceptance requires seed trust and no prior authority","accepted seed",(w,d)=>d.accepted&&w.mode==="seed",(w,d)=>w.seedTrusted&&!w.priorTrusted],
  ["F10",["C38","C47"],"unknown applicability cannot authorize admission","unknown policy applicability",(w,d)=>w.policyApplicability==="unknown",(w,d)=>!d.accepted],
  ["F11",["C38","C47"],"denial cannot authorize admission","known applicable deny",(w,d)=>w.policyApplicability==="true"&&w.policyEffect==="deny",(w,d)=>!d.accepted],
  ["F12",["C17","C45"],"admission implies selected current qualifying value, exact coverage and competent grant","accepted",(w,d)=>d.accepted,(w,d)=>d.s.active?.value===1&&eq(d.cv.expected,d.cv.submitted)&&w.grantAdmit&&d.policy==="permit"],
  ["F13",["C51"],"unreleased existence and payload produce invariant withheld result","no release of existence",(w,d)=>!grant(w,"read")||!w.releaseExistence,(w,d)=>eq(d.observation,{existence:{status:"withheld"},payload:{status:"withheld"}})],
  ["F14",["C51"],"unreleased payload never observable","no release payload",(w,d)=>!w.releasePayload,(w,d)=>d.observation.payload.status==="withheld"],
  ["F15",["C27"],"inverse preserves exact historical selection, frame and typed values","all worlds",(w,d)=>true,(w,d)=>{const q=inverse(d.projection);return eq(q.frame,{partition:w.partition,watermark:w.watermark,knownAt:w.knownAt,validAt:w.validAt})&&eq(q.selection,d.s)&&eq(project(q.selection,q.frame),d.projection)}],
  ["F16",["C51","C38"],"semantic admission does not confer read release","accepted but read grant false",(w,d)=>d.accepted&&!w.grantRead,(w,d)=>d.observation.existence.status==="withheld"&&d.observation.payload.status==="withheld"]
 ];
 // Enumeration of all typed worlds. Two distinct worlds can represent different legitimate histories.
 const rows=obligations.map(([id,contracts,claim,premise])=>({id,contracts,claim,premise,premiseCount:0,counterexampleCount:0,premiseWitness:null,countermodel:null}));
 // Stronger conjectures intentionally challenged in the same theory, not passed as obligations.
 const challenges=[
  ["X01","valid prior assessment always implies present acceptance",(w,d)=>w.firstValue===1,(w,d)=>d.accepted],
  ["X02","internal acceptance implies observer disclosure",(w,d)=>d.accepted,(w,d)=>d.observation.payload.status==="known"],
  ["X03","visible historical revision always remains active",(w,d)=>d.s.visible.some(r=>r.seq===1),(w,d)=>d.s.active?.seq===1],
  ["X04","projection that retains only value preserves revision identity",(w,d)=>!!d.s.active,(w,d)=>d.s.active.seq===1]
 ];
 const xr=challenges.map(([id,claim])=>({id,claim,premiseCount:0,counterexampleCount:0,firstCountermodel:null}));
 const classes=new Map(),projectionClasses=new Map();let worlds=0,accepted=0,obsMismatches=0,projectionMismatches=0,obsComparisons=0,projectComparisons=0,firstAccepted=null;
 function small(w,d){return {world:{...w},active:d.s.active?.id??null,assessment:d.a.status,coverage:d.cv.pass,accepted:d.accepted,observation:d.observation}}
 function visit(w){
  worlds++;const d=derive(w);if(d.accepted){accepted++;if(!firstAccepted)firstAccepted=small(w,d)}
  for(let i=0;i<obligations.length;i++){const a=obligations[i],r=rows[i];if(!a[4](w,d))continue;r.premiseCount++;if(!r.premiseWitness)r.premiseWitness=small(w,d);if(!a[5](w,d)){r.counterexampleCount++;if(!r.countermodel)r.countermodel=small(w,d)}}
  for(let i=0;i<challenges.length;i++){const a=challenges[i],r=xr[i];if(!a[2](w,d))continue;r.premiseCount++;if(!a[3](w,d)){r.counterexampleCount++;if(!r.firstCountermodel)r.firstCountermodel=small(w,d)}}
  const k=lowKey(w,d.s),o=canon(d.observation),p=classes.get(k);
  if(p!==undefined){obsComparisons++;if(p!==o)obsMismatches++}else classes.set(k,o);
  // Independent semantic equality key for this fragment is canonical record selection and frame.
  const semantic=canon([w.partition,w.watermark,w.knownAt,w.validAt,d.s]),encoded=canon(d.projection);
  const existing=projectionClasses.get(encoded);if(existing!==undefined){projectComparisons++;if(existing!==semantic)projectionMismatches++}else projectionClasses.set(encoded,semantic);
 }
 const entries=Object.entries(domains);function enumerate(i,w){if(i===entries.length){visit(w);return}const [k,vs]=entries[i];for(const v of vs){w[k]=v;enumerate(i+1,w)}}
 enumerate(0,{});
 rows.forEach(r=>r.entailed=r.premiseCount>0&&r.counterexampleCount===0);
 // Correction: X04 is a deliberately stronger false proposition, not itself a pairwise collision theorem; explicit collision witness below.
 const l={firstValue:1,secondValue:1,watermark:1,knownAt:1,validAt:2,partition:"P",grantRead:true,grantAdmit:true,policyEffect:"permit",policyApplicability:"true",policyComplete:true,evidenceIndependent:true,evidenceVerified:true,coverageSubmitted:"exact",mode:"evolution",priorTrusted:true,seedTrusted:false,releaseExistence:true,releasePayload:true};
 const left=derive(l),right=derive({...l,watermark:2});
 const collision={sameValue:left.s.active.value===right.s.active.value,differentRevision:!eq(left.s.active.id,right.s.active.id),left:left.s.active.id,right:right.s.active.id};
 return {candidateRevision:c.source.revision,signature,domains,formalSemantics:["Visible(r,w) iff r.seq<=w.watermark and r.recordedAt<=w.knownAt.","Suppressed(r,w) iff some visible replacement names r and effective boundary<=validAt.","Active(r,w) iff visible, in exact partition, valid at time and not suppressed.","Assessment derives status and exact criterion subject from active revision and independently fixed evidence facts; coverage requires nonempty exact required population and passing determination.","Admission iff active, complete passing coverage, competent admit grant, exact qualified policy, and independently fixed seed XOR prior evolution authority.","Internal projection preserves frame and exact visible records; observer projection is separately authorized and may deliberately lose information.","Observer equivalence partitions worlds by fixed public frame and independently released input observations. Compare each member to representative; by equality transitivity this covers every pair in class."],scope:"Single finite many-sorted history/selection/value/support/assurance/authority/projection/disclosure theory. One logical subject, two immutable revisions, two partitions, one concrete Person type and score feature, one policy, one criterion, one claim, one public observation slot, two facets. Journal metadata, replacement authorization and trust facts assumed in finite profile; no full record population, arbitrary nested values, signature verification, grant delegation, quantified inference or complete normative translation. Evidence booleans denote independently fixed facts, not verified operational evidence. All claims conditional on definitions and finite bounds. Not independent assessment.",stats:{worlds,accepted,obligations:rows.length,entailed:rows.filter(x=>x.entailed).length,observerClasses:classes.size,observerComparisons:obsComparisons,observerMismatches:obsMismatches,projectionClasses:projectionClasses.size,projectionComparisons:projectComparisons,projectionMismatches,challenges:challenges.length,refuted: xr.filter(x=>x.counterexampleCount>0).length},firstAccepted,obligations:rows,adversarialConjectures:xr,lossyProjectionCounterexample:collision,conditionalDerivations:["For each admitted world, coverage definition yields exact nonempty matching population and passing assessment, while assessment definition yields active value one and established evidence facts; conjunction with grant and selected trust follows acceptance definition.","For fixed observer frame and allowed release facts, existence and payload output each depend only on released source components, or are constant withheld. Equality on those components implies equal outputs by congruence. This does not establish full C51 facets or channels.","For finite histories of declared product shape, inverse reconstructs each identity component, field and ordered revision list; selected active identity resolves uniquely within that list by construction. Both inverse laws follow for the image domain. Whole catalogue correspondence remains open."]};
}
const r=qualify(JSON.parse(readFileSync(process.argv[2],'utf8')));console.log(JSON.stringify(r,null,2));if(r.stats.entailed!==r.stats.obligations||r.stats.observerMismatches||r.stats.projectionMismatches)process.exitCode=1;
