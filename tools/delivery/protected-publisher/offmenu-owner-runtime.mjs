// Trusted owner-side runtime binding, separate from candidate and model state.
// This module does not obtain creds, create PRs, launch a validator, or approve
// evidence. All adapters are existing owner methods in the trusted caller.
import {execFileSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import {lstatSync,realpathSync,readFileSync,mkdirSync,mkdtempSync,writeFileSync,rmSync} from 'node:fs';
import {resolve,join,dirname} from 'node:path';
import {pathToFileURL} from 'node:url';
import {advanceVerifiedOffmenu,advanceVerifiedOffmenuProfile,verifyOffmenuOwnerBinding,verifyOffmenuProfileBinding,offmenuPublicBranch} from './offmenu-owner-integration.mjs';

const MAX_BYTES = 1024*1024;
const fail = why=>{throw Error('offmenu-incumbent-runtime-held: '+why)};
const sha = bytes=>createHash('sha256').update(bytes).digest('hex');
const hex = (value,n=64)=>typeof value==='string' && new RegExp('^[a-f0-9]{'+n+'}$').test(value);
const safe = (value,kind)=>{
  if(typeof value!=='string'||!value.startsWith('/')||resolve(value)!==value||realpathSync(value)!==value)
    fail('noncanonical '+kind);
  const stat=lstatSync(value);
  if((kind==='directory'?!stat.isDirectory():!stat.isFile()) || stat.isSymbolicLink() ||
      (stat.mode&0o022) || (kind==='file' && stat.nlink!==1)) fail('unsafe '+kind);
  return stat;
};
const stable = value=>value===null||typeof value!=='object'?value:Array.isArray(value)?value.map(stable):
  Object.fromEntries(Object.keys(value).sort().map(k=>[k,stable(value[k])]));
// Python Controller JSON fingerprints use ensure_ascii. Serialize the exact
// same canonical JSON; never rely on a JS-only hash of an arbitrary Unicode string.
const canonical=value=>JSON.stringify(stable(value)).replace(/[\u007f-\uffff]/g,c=>'\\u'+c.charCodeAt(0).toString(16).padStart(4,'0'));
const fingerprint=value=>sha(canonical(value));
function boundedJSON(value){
  const raw=JSON.stringify(value);
  if(typeof raw!=='string'||Buffer.byteLength(raw)>MAX_BYTES) fail('oversized owner evidence');
  return raw;
}
function pinnedJSON(path,expected){
  if(!hex(expected)||safe(path,'file').size>MAX_BYTES)fail('owner evidence identity');
  const bytes=readFileSync(path);
  if(sha(bytes)!==expected)fail('owner evidence changed');
  return JSON.parse(bytes);
}

// The operator-provided runtime descriptor is trusted configuration, not a
// persisted candidate or issue-supplied string. The installer already verified
// the dependency pin closure; the actual source/Python bytes are rechecked.
// Claim root is the incumbent directory, not a new aggregate scheduler claim.
export function openOffmenuOwnerRuntime(runtime,binding) {
  const {source,python,claimRoot,sourceRevision,sourceHashes,pythonHash}=runtime;
  safe(source,'directory');safe(python,'file');safe(claimRoot,'directory');
  if(!hex(sourceRevision,40)||!hex(pythonHash)||sha(readFileSync(python))!==pythonHash)
    fail('runtime identity');
  // The operator's checked-out exact OffMenu source is not the candidate.
  const files=['tools/delivery/integration-gateway.mjs','src/offmenu/delivery/integration.py',
    'src/offmenu/delivery/engine.py','tools/delivery/integration-policy.json','tools/delivery/capacity-policy.json'];
  const env={PATH:'/usr/bin:/bin',LANG:'C.UTF-8',PYTHONPATH:join(source,'src'),
    GIT_CONFIG_NOSYSTEM:'1',GIT_CONFIG_GLOBAL:'/dev/null',LANGSMITH_TRACING:'false',LANGCHAIN_TRACING_V2:'false'};
  const git=args=>execFileSync('/usr/bin/git',['--no-replace-objects','-c','safe.directory='+source,'-C',source,...args],
    {encoding:'buffer',env,timeout:5000,maxBuffer:MAX_BYTES});
  if(git(['rev-parse','HEAD']).toString().trim()!==sourceRevision ||
     git(['status','--porcelain','--untracked-files=all']).length)fail('owner source revision');
  for(const name of files){
    const path=join(source,name);
    safe(path,'file');
    if(!hex(sourceHashes?.[name])||sha(readFileSync(path))!==sourceHashes[name] ||
       sha(git(['show',sourceRevision+':'+name]))!==sourceHashes[name])fail('owner source bytes');
  }
  const policy=JSON.parse(readFileSync(join(source,files[3])));
  const capacity=JSON.parse(readFileSync(join(source,files[4])));
  if(fingerprint(policy)!==binding.policy_sha256||fingerprint(capacity)!==binding.capacity_policy_sha256)
    fail('incumbent policy changed');
  // The original Controller binds its exact hash/claim under the existing
  // repository lock. The directory is deterministic for the *binding*, so a
  // lost response re-enters the original rather than generating a new claim.
  const directory=join(claimRoot,'transaction-'+fingerprint(binding));
  const tmp=mkdtempSync(join(claimRoot,'.native-owner-call-'));
  try{
    const input=join(tmp,'binding.json');
    writeFileSync(input,boundedJSON(binding),{flag:'wx',mode:0o600});
    const call=(action,args=[])=>{
      const raw=execFileSync(python,['-B','-m','offmenu.delivery.integration',action,
        '--directory',directory,'--binding',input,'--claim-root',claimRoot,...args],{
          cwd:source,env,encoding:'utf8',timeout:120000,maxBuffer:MAX_BYTES,stdio:['ignore','pipe','pipe']});
      return JSON.parse(raw);
    };
    let sequence=0;
    const controller={
      step:async(observation)=>{
        const path=join(tmp,'observation-'+(++sequence)+'.json');
        writeFileSync(path,boundedJSON(observation),{flag:'wx',mode:0o600});
        return call('step',['--observation',path]);
      },
      outcome:async(kind,outcome)=>call('api-outcome',['--kind',kind,'--outcome',outcome])
    };
    return {controller,dispose:()=>rmSync(tmp,{recursive:true,force:true}),
      gatewayPath:join(source,files[0]),directory};
  }catch(error){rmSync(tmp,{recursive:true,force:true});throw error}
}

// Derive the exact incumbent binding from the already owner-observed original
// PR and independent validation/review materials. This is a projection of
// authenticated owner facts, never a way to make up the missing receipt.
export function bindingFromOwnerMaterial(stage,material) {
  return verifyOffmenuOwnerBinding(stage,deriveOwnerBinding(stage,material));
}
function bindingFromProfileOwnerMaterial(stage,material,proof,ownerConfigSHA,fullIssueAcceptance) {
  if(!proof?.validation||fingerprint(material.validation)!==fingerprint(proof.validation)||
      (fullIssueAcceptance===undefined ? material?.full_issue_acceptance!==undefined :
       !material?.full_issue_acceptance||fingerprint(material.full_issue_acceptance)!==fingerprint(fullIssueAcceptance.receipt)))
    fail('unbound profile validation or full acceptance');
  return verifyOffmenuProfileBinding(stage,deriveOwnerBinding(stage,material),proof,ownerConfigSHA,fullIssueAcceptance);
}
function deriveOwnerBinding(stage,material) {
  const v=material?.validation,review=material?.review,pr=material?.github;
  if(!v||!review||!pr||v.repository!==stage.repository||v.branch!==offmenuPublicBranch(stage)||
      v.head!==stage.head||v.base!==stage.base||v.tree!==stage.tree||v.status!=='succeeded'||
      !Array.isArray(material.implementation_actors)||!Array.isArray(material.changed_paths)||
      JSON.stringify(material.changed_paths)!==JSON.stringify(stage.paths)||
      JSON.stringify(v.source_paths)!==JSON.stringify(stage.paths)||
      review.head!==stage.head||review.base!==stage.base||
      review.validation_receipt_sha256!==fingerprint(v)||
      pr.repository!==stage.repository||pr.number<1||pr.head!==stage.head||
      pr.base!==stage.base||pr.head_branch!==offmenuPublicBranch(stage)||pr.base_branch!=='develop'||
      fingerprint(material.integration_policy)!==material.policy_sha256)
    fail('original independent evidence unavailable');
  const binding={version:4,repository:stage.repository,pr_number:pr.number,
    issue_id:stage.issue_id,owner:material.publisher_owner,head:stage.head,base:stage.base,
    tree:stage.tree,policy_sha256:material.policy_sha256,capacity_policy_sha256:material.capacity_policy_sha256,
    validation_operation_key:v.operation_key,outputs:v.outputs,head_branch:offmenuPublicBranch(stage),
    validation_contract:{version:1,route:v.route,implementation_actors:material.implementation_actors,
      source_paths:material.changed_paths,receipt_sha256:fingerprint(v),
      scope_review_sha256:v.route==='windmill'?null:fingerprint(material.scope_review),
      policy_adoption_sha256:fingerprint(material.policy_adoption)}};
  if(material.full_issue_acceptance){
    binding.project_id=material.full_issue_acceptance.project_id;
    binding.full_issue_acceptance_sha256=fingerprint(material.full_issue_acceptance);
  }
  return binding;
}

// Owner material is independently retained in existing custody. Do not reuse
// prior validation/review; current observation must contain the exact v4
// receipt/review and policy adoption names pinned to this immutable binding.
// This wrapper never constructs success or supplies acceptance from run status.
export async function runIncumbentOffmenuOwner(args) {
  return runIncumbentOwner(args,null);
}
export async function runIncumbentOffmenuProfile(args,profileTransport) {
  if(!profileTransport||![JSON.stringify(['ownerConfigSHA','proof']),JSON.stringify(['fullIssueAcceptance','ownerConfigSHA','proof'])].includes(JSON.stringify(Object.keys(profileTransport).sort())))
    fail('explicit owner profile transport required');
  return runIncumbentOwner(args,profileTransport);
}
async function runIncumbentOwner({runtime,stage,binding,materialRef,observe,github,linear},profileTransport) {
  safe(runtime.claimRoot,'directory');
  if(!materialRef || typeof materialRef.path!=='string' ||
      (dirname(materialRef.path)!==runtime.claimRoot &&
       !materialRef.path.startsWith(runtime.claimRoot+'/')))fail('owner material outside incumbent custody');
  const material=pinnedJSON(materialRef.path,materialRef.sha256);
  const b=profileTransport===null?bindingFromOwnerMaterial(stage,material):
    bindingFromProfileOwnerMaterial(stage,material,profileTransport.proof,profileTransport.ownerConfigSHA,profileTransport.fullIssueAcceptance);
  if(binding!==undefined&&fingerprint(binding)!==fingerprint(b))fail('owner binding changed');
  const c=b.validation_contract;
  if(material?.publisher_owner!==b.owner || material.github?.number!==b.pr_number ||
      material.source_tree!==b.tree || !material.source_clean ||
      material.policy_sha256!==b.policy_sha256 || material.capacity_policy_sha256!==b.capacity_policy_sha256 ||
      fingerprint(material.policy_adoption)!==c.policy_adoption_sha256 ||
      fingerprint(material.validation)!==c.receipt_sha256 ||
      (c.route==='independent-cloud'&&fingerprint(material.scope_review)!==c.scope_review_sha256))
    fail('unbound original owner material');
  // The real Controller validates the receipt and independent semantic review;
  // these immutable fields cannot be replaced by a fresh remote response.
  const staticKeys=['publisher_owner','integration_policy','policy_adoption','accepted_policy_at_base_sha256',
    'policy_sha256','capacity_policy_sha256','changed_paths','implementation_actors','scope_review',
    'validation','review','source_tree','source_clean','publication_triggers_actions','unresolved_findings',
    'automatic_integration_enabled','full_issue_acceptance'];
  const freshObserve=async()=>{
    const current=await observe();
    for(const key of staticKeys){
      if(JSON.stringify(stable(current[key]))!==JSON.stringify(stable(material[key])))
        fail('owner evidence changed during original');
    }
    return current;
  };
  const runtimeHandle=openOffmenuOwnerRuntime(runtime,b);
  try{
    const {advanceIntegration}=await import(pathToFileURL(runtimeHandle.gatewayPath));
    const opts={stage,binding:b,controller:runtimeHandle.controller,github,linear,observe:freshObserve,advanceIntegration};
    return profileTransport===null?await advanceVerifiedOffmenu(opts):
      await advanceVerifiedOffmenuProfile({...opts,...profileTransport});
  }finally{runtimeHandle.dispose()}
}
