// Explicit offline fixture: real OffMenu Controller/advanceIntegration, local
// disposable Git, simulated forge and tracker. No production state or provider.
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import {mkdtempSync,mkdirSync,writeFileSync,readFileSync,rmSync,realpathSync} from 'node:fs';
import {join,dirname} from 'node:path';
import {tmpdir} from 'node:os';
import {pathToFileURL} from 'node:url';
import {advanceVerifiedOffmenu,verifyOffmenuOwnerBinding} from '../../../tools/delivery/protected-publisher/offmenu-owner-integration.mjs';
import {runIncumbentOffmenuOwner} from '../../../tools/delivery/protected-publisher/offmenu-owner-runtime.mjs';
const [python,source,runtimePython] = process.argv.slice(2);
assert.ok(python?.startsWith('/tmp/') && source?.startsWith('/tmp/') && realpathSync(source)===source);
const policy = JSON.parse(readFileSync(join(source,'tools/delivery/integration-policy.json'),'utf8'));
const capacity = JSON.parse(readFileSync(join(source,'tools/delivery/capacity-policy.json'),'utf8'));
const {advanceIntegration} = await import(pathToFileURL(join(source,'tools/delivery/integration-gateway.mjs')));
const ROOT = mkdtempSync(join(tmpdir(),'offmenu-owner-v4-fixture-'));
const owner = 'offmenu-policy-integration-worker';
const project='ce60c1ab-a732-4a71-8471-14c9dc393886';
const repo='maldous/offmenu';
const targets=[
  ['UIF-1614','cefa6f67-3694-4bf6-b7bf-2bddc4c8fa9e',['scripts/mobile-preflight.mjs','tests/web/mobile-preflight.test.mjs']],
  ['UIF-1611','b882a9d0-8c1c-4a70-94cb-4308b8c55cb3',['apps/web/src/recall-scope-model.js','tests/web/recall-scope-model.test.mjs']]
];
const canonical = x=>x===null || typeof x!=='object' ? x : Array.isArray(x)?x.map(canonical):
  Object.fromEntries(Object.keys(x).sort().map(k=>[k,canonical(x[k])]));
const hash = x=>createHash('sha256').update(typeof x==='string'?x:JSON.stringify(canonical(x))).digest('hex');
function fixture(label,target,cloud=false,generic=false) {
  const [identifier,issue_id,paths]=target;
  const dir=join(ROOT,label); mkdirSync(dir,{mode:0o700});
  const work=join(dir,'git'); mkdirSync(work);
  const git=(...args)=>execFileSync('/usr/bin/git',['-C',work,...args],{encoding:'utf8',env:{
    PATH:'/usr/bin:/bin',HOME:dir,GIT_CONFIG_NOSYSTEM:'1',GIT_CONFIG_GLOBAL:'/dev/null',
    GIT_AUTHOR_NAME:'Fixture',GIT_AUTHOR_EMAIL:'fixture@example.invalid',
    GIT_COMMITTER_NAME:'Fixture',GIT_COMMITTER_EMAIL:'fixture@example.invalid'
  }}).trim();
  git('init','-qb','develop');
  for(const path of paths) {mkdirSync(dirname(join(work,path)),{recursive:true});writeFileSync(join(work,path),'fixture before\n')}
  git('add','.');git('commit','-qm','base');
  const base=git('rev-parse','HEAD'),branch='feature/'+identifier.toLowerCase()+'-fixture';
  git('checkout','-qb',branch);
  for(const path of paths)writeFileSync(join(work,path),'fixture after\n');
  git('commit','-qam','synthetic candidate');
  const head=git('rev-parse','HEAD'),tree=git('rev-parse','HEAD^{tree}');
  git('checkout','-q','develop');
  const stage={issue_id,identifier,route_key:'offmenu',repository:repo,branch,run_id:'synthetic-original',
    head,base,tree,handoff_sha256:hash('synthetic-handoff'),paths};
  if(generic){
    stage.run_id='run-'+'c'.repeat(16);stage.public_branch='feature/'+identifier.toLowerCase()+'-'+head.slice(0,12);
    const authority={owner_id:'ba297b04-d7be-4b25-b9ae-27cecdf3d411',issue_id,team_id:'53f584e7-70a1-4b1e-b982-b815210e47d4',
      project_id:project,repository:'https://github.com/'+repo+'.git',public:true,ordinary_source:true,
      description_sha256:hash('fixture-owner-description'),paths};
    stage.owner_source_projection={version:'offmenu-original-ordinary-source/v1',issue_id,identifier,run_id:stage.run_id,
      repository:repo,branch,public_branch:stage.public_branch,base,head,tree,paths,handoff_sha256:stage.handoff_sha256,
      source_authority_sha256:hash(authority),source_authority:authority};
  }
  const publicBranch=stage.public_branch??branch;
  const b={version:4,repository:repo,pr_number:217,issue_id,owner,project_id:project,
    head_branch:publicBranch,head,base,tree,policy_sha256:hash(policy),capacity_policy_sha256:hash(capacity),
    validation_operation_key:hash(label),outputs:Object.fromEntries(paths.map(p=>[p,hash(git('show',head+':'+p)+'\n')]))};
  const actors=['fixture-author','fixture-provenance-owner'];
  const adoption={kind:'integration-policy-adoption-v1',decision:'adopted',owner,policy_sha256:b.policy_sha256,
    policy_source_head:'9'.repeat(40),independent_review_evidence_id:'fixture-adoption',
    previous_policy_sha256:'1'.repeat(64),verification:{kind:'prior-policy',policy_sha256:'1'.repeat(64),
    validation_receipt_sha256:'2'.repeat(64)}};
  const scope={kind:'foo-independence-review-v1',classification:'foo-independent',repository:repo,head,base,tree,
    source_paths:paths,independent:true,reviewer:'fixture-scope-reviewer',provider:'fixture-provider',
    requested_model:'fixture-model',resolution_status:'unknown',resolved_model:null,verdict:'accept',
    findings:[],evidence_id:'synthetic-scope',rationale:'Pure fixture source'};
  const receipt={operation_key:b.validation_operation_key,status:'succeeded',head,base,tree,branch:publicBranch,repository:repo,
    source_paths:paths,outputs:b.outputs,policy_sha256:b.policy_sha256,capacity_policy_sha256:b.capacity_policy_sha256,
    route:cloud?'independent-cloud':'windmill',child_tree_gone:true,reconcile_required:false,
    validator_revision:base,independent:true,executor_actor:'fixture-validator',evidence_id:'synthetic-validation',
    environment_sha256:hash('environment'),dependencies_sha256:hash('dependencies'),
    checks:[{id:'synthetic',argv:['fixture-test'],required:true,status:'succeeded',exit_code:0,
      skipped:false,log_sha256:hash('log')}]};
  if(!cloud)receipt.windmill_job_id='synthetic-windmill-id';
  b.validation_contract={version:1,route:receipt.route,implementation_actors:actors,source_paths:paths,
    scope_review_sha256:cloud?hash(scope):null,receipt_sha256:hash(receipt),policy_adoption_sha256:hash(adoption)};
  const acceptance={version:1,issue_id,project_id:project,owner,decision:'accepted',scope:'full-issue',
    evidence_id:'synthetic-full-issue'};
  b.full_issue_acceptance_sha256=hash(acceptance);
  const snapshot={publisher_owner:owner,policy_sha256:b.policy_sha256,capacity_policy_sha256:b.capacity_policy_sha256,
    github:{repository:repo,number:b.pr_number,merged:false,state:'open',draft:false,head,base,head_branch:publicBranch,
      base_branch:'develop',mergeable:true},integration_policy:policy,policy_adoption:adoption,
    accepted_policy_at_base_sha256:b.policy_sha256,changed_paths:paths,implementation_actors:actors,
    validation:receipt,review:{head,base,independent:true,reviewer:'fixture-semantic-reviewer',provider:'fixture-provider',
      requested_model:'fixture-model',resolution_status:'unknown',resolved_model:null,verdict:'accept',findings:[],
      evidence_id:'synthetic-review',scope_review_sha256:b.validation_contract.scope_review_sha256,
      validation_receipt_sha256:b.validation_contract.receipt_sha256},
    source_tree:tree,source_clean:true,publication_triggers_actions:false,unresolved_findings:[],
    automatic_integration_enabled:true,full_issue_acceptance:acceptance,
    linear:{id:issue_id,project_id:project,state:'In Review'}};
  if(cloud)snapshot.scope_review=scope;
  const bindingFile=join(dir,'binding.json');writeFileSync(bindingFile,JSON.stringify(b),{mode:0o600});
  const claims=join(dir,'claims');mkdirSync(claims,{mode:0o700});
  const selected=join(claims,'candidate');
  const pythonCall=(action,...args)=>JSON.parse(execFileSync(python,['-B','-m','offmenu.delivery.integration',action,
    '--directory',selected,'--binding',bindingFile,'--claim-root',claims,...args],
    {encoding:'utf8',env:{PATH:'/usr/bin:/bin',LANG:'C.UTF-8',PYTHONPATH:join(source,'src')},cwd:source}));
  const controller={step:async(observation)=>{
    const f=join(dir,'observation.json');writeFileSync(f,JSON.stringify(observation),{mode:0o600});
    return pythonCall('step','--observation',f);
  },outcome:async(kind,outcome)=>pythonCall('api-outcome','--kind',kind,'--outcome',outcome)};
  const counts={merge:0,linear:0}; let uncertain=false;
  const github={getPullRequest:async()=>({merged:snapshot.github.merged,head_sha:head,base_sha:base,
    base:'develop',head:publicBranch,draft:false,mergeable:true}),mergePullRequest:async(request)=>{
      counts.merge++;
      assert.deepEqual(request,{repository_full_name:repo,pr_number:217,expected_head_sha:head,merge_method:'merge'});
      if(uncertain)throw Error('synthetic lost response before observed effect');
      git('merge','--no-ff','-qm','fixture merge',branch);
      const merge=git('rev-parse','HEAD');
      snapshot.github={...snapshot.github,merged:true,state:'closed',merge_commit_sha:merge};
      snapshot.merge_commit={sha:merge,parents:git('show','-s','--format=%P',merge).split(' '),tree:git('rev-parse','HEAD^{tree}')};
      snapshot.develop_contains_merge=true;return {merged:true};
  }};
  const linear={completeIssue:async(id,meta)=>{
    counts.linear++;assert.equal(id,issue_id);assert.equal(meta.merge_commit_sha,snapshot.merge_commit.sha);
    assert.equal(meta.validation_operation_key,b.validation_operation_key);snapshot.linear.state='Done';
  }};
  const observe=async()=>({...structuredClone(snapshot),observed_at:Date.now()/1000});
  return {stage,binding:b,controller,github,linear,observe,advanceIntegration,snapshot,counts,claims,
    makeUncertain:()=>{uncertain=true},
    removeAcceptance:()=>{delete b.project_id;delete b.full_issue_acceptance_sha256;
      delete snapshot.full_issue_acceptance;writeFileSync(bindingFile,JSON.stringify(b),{mode:0o600});},git};
}
try {
  for(const [i,target] of targets.entries()) {
    const f=fixture('normal-'+i,target,!!i);
    const result=await advanceVerifiedOffmenu(f);
    assert.equal(result.status,'accepted',JSON.stringify(result));
    assert.deepEqual(f.counts,{merge:1,linear:1});
    assert.equal(f.git('rev-parse','HEAD^{tree}'),f.stage.tree);
    assert.equal((await advanceVerifiedOffmenu(f)).status,'accepted');
    assert.deepEqual(f.counts,{merge:1,linear:1});
    console.log(target[0],'actual controller + gateway + local Git merge + tracker readback passed');
  }
  const g=fixture('generic-authority',['UIF-9001','aaaabbbb-cccc-4ddd-8eee-ffffffffffff',
    ['apps/web/src/fixture.js','tests/web/fixture.test.mjs']],false,true);
  assert.throws(()=>verifyOffmenuOwnerBinding({...g.stage,owner_source_projection:{...g.stage.owner_source_projection,
      source_authority_sha256:'0'.repeat(64)}},g.binding),/owner-source-authority/);
  assert.throws(()=>verifyOffmenuOwnerBinding({...g.stage,owner_source_projection:undefined},g.binding),/native-stage/);
  assert.deepEqual(g.counts,{merge:0,linear:0});
  assert.equal((await advanceVerifiedOffmenu(g)).status,'accepted');
  assert.deepEqual(g.counts,{merge:1,linear:1});
  assert.equal(g.git('rev-parse','HEAD^{tree}'),g.stage.tree);
  assert.equal((await advanceVerifiedOffmenu(g)).status,'accepted');
  assert.deepEqual(g.counts,{merge:1,linear:1});
  console.log('generic immutable owner original actual existing v4 controller/merge/readback passed');
  const u=fixture('uncertain',targets[0]);u.makeUncertain();
  const initial=await advanceVerifiedOffmenu(u);
  assert.equal(initial.status,'reconciliation-required');
  assert.equal((await advanceVerifiedOffmenu(u)).status,'reconciliation-required');
  assert.deepEqual(u.counts,{merge:1,linear:0});
  const partial=fixture('legacy-no-acceptance',targets[0]);partial.removeAcceptance();
  assert.equal((await advanceVerifiedOffmenu(partial)).status,'merge-verified');
  assert.deepEqual(partial.counts,{merge:1,linear:0});
  const bad=fixture('missing-review',targets[1],true);bad.snapshot.review.verdict='pending';
  assert.notEqual((await advanceVerifiedOffmenu(bad)).status,'accepted');
  assert.deepEqual(bad.counts,{merge:0,linear:0});
  assert.throws(()=>verifyOffmenuOwnerBinding({...bad.stage,paths:['AGENTS.md']},bad.binding),/native-stage/);
  assert.throws(()=>verifyOffmenuOwnerBinding(bad.stage,{...bad.binding,project_id:'foreign'}),/incumbent-v4/);
  console.log('unknown effect no replay; legacy source merge without issue acceptance not settled; missing review and wrong scope refused');
  if(runtimePython){
    assert.ok(runtimePython.startsWith('/tmp/'));
    const sourceRevision=execFileSync('/usr/bin/git',['-C',source,'rev-parse','HEAD'],{encoding:'utf8'}).trim();
    const files=['tools/delivery/integration-gateway.mjs','src/offmenu/delivery/integration.py',
      'src/offmenu/delivery/engine.py','tools/delivery/integration-policy.json','tools/delivery/capacity-policy.json'];
    const actualHash=p=>createHash('sha256').update(readFileSync(p)).digest('hex');
    for(const [i,target] of targets.entries()){
      const f=fixture('owner-runtime-'+i,target,!!i);
      const path=join(f.claims,'owner-original-observation.json');
      writeFileSync(path,JSON.stringify(f.snapshot),{mode:0o600});
      const materialRef={path,sha256:actualHash(path)};
      const runtime={source,sourceRevision,sourceHashes:Object.fromEntries(files.map(n=>[n,actualHash(join(source,n))])),
        python:runtimePython,pythonHash:actualHash(runtimePython),claimRoot:f.claims};
      assert.equal((await runIncumbentOffmenuOwner({...f,runtime,materialRef})).status,'accepted');
      assert.deepEqual(f.counts,{merge:1,linear:1});
      assert.equal((await runIncumbentOffmenuOwner({...f,runtime,materialRef})).status,'accepted');
      assert.deepEqual(f.counts,{merge:1,linear:1});
      console.log(target[0],'pinned owner runtime and independently supplied synthetic material composition passed');
    }
  }

} finally {rmSync(ROOT,{recursive:true,force:true})}
