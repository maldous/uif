// Owner-only composition of native verified stage and the incumbent OffMenu v4
// Controller/advanceIntegration. No credentials, observations, receipts or
// publication authority are obtained from a coding child's report. The caller
// is the existing authenticated owner, supplying the independently verified
// native stage, immutable Controller binding, existing Controller/gateway
// methods and freshly observed owner facts. This does not create a PR or claim,
// replace the incumbent validation/review contract, or change policy.
import {createHash} from 'node:crypto';
const PROJECT = 'ce60c1ab-a732-4a71-8471-14c9dc393886';
const REPO = 'maldous/offmenu';
const OWNER = 'offmenu-policy-integration-worker';
const ISSUES = {
  'cefa6f67-3694-4bf6-b7bf-2bddc4c8fa9e': {
    identifier: 'UIF-1614', paths: ['scripts/mobile-preflight.mjs','tests/web/mobile-preflight.test.mjs'] },
  'b882a9d0-8c1c-4a70-94cb-4308b8c55cb3': {
    identifier: 'UIF-1611', paths: ['apps/web/src/recall-scope-model.js','tests/web/recall-scope-model.test.mjs'] }
};
const fail = reason => { throw Error('offmenu-owner-binding-held: '+reason); };
const sha = (v,n=40) => typeof v === 'string' && new RegExp('^[0-9a-f]{'+n+'}$').test(v);
const eq = (a,b) => JSON.stringify(a) === JSON.stringify(b);
const sortedUnique = a => Array.isArray(a) && a.length && a.every(x=>typeof x==='string') &&
  eq(a,[...new Set(a)].sort());

const ID_FIELDS=['issue_id','run_id','repository','branch','public_branch','base','head','tree','paths'];
const AUTH_FIELDS=['owner_id','issue_id','team_id','project_id','repository','public','ordinary_source','description_sha256','paths'];
const PROJECTION_FIELDS=[...ID_FIELDS,'version','identifier','handoff_sha256','source_authority','source_authority_sha256'];
const exactFields=(value,fields)=>value!==null&&typeof value==='object'&&!Array.isArray(value)&&eq(Object.keys(value).sort(),[...fields].sort());
const stable=value=>value===null||typeof value!=='object'?value:Array.isArray(value)?value.map(stable):
  Object.fromEntries(Object.keys(value).sort().map(k=>[k,stable(value[k])]));
const fingerprint=value=>createHash('sha256').update(JSON.stringify(stable(value)).replace(/[\u007f-\uffff]/g,c=>'\\u'+c.charCodeAt(0).toString(16).padStart(4,'0'))).digest('hex');
const webPath=p=>typeof p==='string'&&/^(?:(?:apps\/web\/(?:src|server|assets)|tests\/web)\/[A-Za-z0-9_-]+(?:\/[A-Za-z0-9_-]+)*(?:\.[A-Za-z0-9_-]+)*\.(?:mjs|js|mts|html|css|json|svg|txt|md|webmanifest)|scripts\/(?:mobile|web)-[A-Za-z0-9_-]+\.(?:mjs|js))$/.test(p)&&
  !p.toLowerCase().split('/').some(x=>['config','deployment','deploy','secrets','credentials','generated','dist','build','node_modules'].includes(x))&&
  !['agents.md','claude.md','gemini.md','workflow.md','opencode.json','opencode.jsonc','id_rsa','id_ed25519','package.json','package-lock.json','wrangler.json','wrangler.jsonc','netlify.toml','credentials.json','secrets.json'].includes(p.toLowerCase().split('/').at(-1))&&
  !p.toLowerCase().split('/').at(-1).includes('.config.')&&!p.toLowerCase().split('/').at(-1).includes('.env.');

// The protected native owner creates this projection from independently
// validated private original stage + current owner authority. It is not a
// new approval, externally callable API or source authority from model text.
function stageScope(stage) {
  const p=stage?.owner_source_projection;
  if(p===undefined)return ISSUES[stage?.issue_id];
  if(!exactFields(p,PROJECTION_FIELDS)||p.version!=='offmenu-original-ordinary-source/v1'||
      !ID_FIELDS.every(k=>eq(p[k],stage[k]))||p.identifier!==stage.identifier||p.handoff_sha256!==stage.handoff_sha256||
      !/^UIF-[1-9][0-9]*$/.test(p.identifier)||!/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(p.issue_id)||
      !/^run-(?:[a-f0-9]{16}|[0-9]{19,20})$/.test(p.run_id)||!sha(p.handoff_sha256,64)) fail('owner-source-projection');
  const a=p.source_authority;
  if(!exactFields(a,AUTH_FIELDS)||a.owner_id!=='ba297b04-d7be-4b25-b9ae-27cecdf3d411'||
      a.issue_id!==p.issue_id||a.team_id!=='53f584e7-70a1-4b1e-b982-b815210e47d4'||a.project_id!==PROJECT||
      a.repository!=='https://github.com/'+REPO+'.git'||a.public!==true||a.ordinary_source!==true||
      !sha(a.description_sha256,64)||!sortedUnique(a.paths)||!a.paths.every(webPath)||
      p.source_authority_sha256!==fingerprint(a)||!sortedUnique(p.paths)||!p.paths.every(x=>a.paths.includes(x))) fail('owner-source-authority');
  return {identifier:p.identifier,paths:a.paths};
}

// Dormant explicit v2 transport proof. Only the existing authenticated
// Python protected owner may supply a proof after reading the private actual
// enrollment, retained selection, Git stage, and independent receipt; this
// structural check alone never grants authority or runs an effect.
const PROFILE_CONFIG_FIELDS=['version','owner_id','team_id','project_id','repository','policy_sha256',
  'capacity_policy_sha256','qualification_manifest_sha256','artifact_lock_sha256',
  'artifact_intake_receipt_sha256','host_profile_source_sha256','runtime_source_sha256',
  'helper_source_sha256','wrapper_source_sha256','script_hashes','unit_source_review_sha256','profiles'];
const PROFILE_INDEX_FIELDS=['version','issue_id','source_run_id','head','tree','base','source_authority_sha256',
  'owner_config_sha256','selection','operation_key','request_sha256'];
const PROFILE_SELECTION_FIELDS=['version','source_authority_sha256','profile','test_paths','test_blob_sha1','environment_sha256'];
const rawFingerprint=v=>createHash('sha256').update(JSON.stringify(stable(v)).replace(/[\u007f-\uffff]/g,c=>'\\u'+c.charCodeAt(0).toString(16).padStart(4,'0'))+'\n').digest('hex');
const canonicalEqual=(a,b)=>a!==undefined&&b!==undefined&&fingerprint(a)===fingerprint(b);
const profilePath=p=>typeof p==='string'&&p.length<=260&&p.split('/').every(x=>/^[A-Za-z0-9_][A-Za-z0-9_.-]*$/.test(x))&&
  !p.toLowerCase().split('/').some(x=>['config','configuration','deployment','deploy','credentials','secrets','generated','dist','build','node_modules','archive','data','__pycache__'].includes(x))&&
  !['agents.md','claude.md','gemini.md','workflow.md','opencode.json','opencode.jsonc','id_rsa','id_ed25519','package.json','package-lock.json','wrangler.json','wrangler.jsonc','netlify.toml','credentials.json','secrets.json','conftest.py','setup.py'].includes(p.toLowerCase().split('/').at(-1))&&
  !p.toLowerCase().split('/').at(-1).includes('.env.')&&!p.toLowerCase().split('/').at(-1).includes('.config.');
const pythonTest=p=>/^(?:tests|tools\/source-processing\/tests)\/test_[A-Za-z0-9_]+\.py$/.test(p);
const edgeTest=p=>/^tests\/edge\/(?:[A-Za-z0-9_-]+\/)*[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*\.test\.mjs$/.test(p);
function profileStageScope(stage,proof,ownerConfigSHA,binding,fullIssueAcceptance) {
  const p=stage?.owner_profile_projection, c=proof?.configuration, i=proof?.index, r=proof?.request,v=proof?.validation,s=i?.selection;
  if(stage?.owner_source_projection!==undefined||!exactFields(proof,['version','configuration','index','request','tracked_test_blobs','validation'])||
     proof.version!=='offmenu-owner-transport-profile/v2'||!sha(ownerConfigSHA,64)||!exactFields(c,PROFILE_CONFIG_FIELDS)||
     c.version!=='offmenu-owner-profile-config/v2'||rawFingerprint(c)!==ownerConfigSHA||
     c.owner_id!=='ba297b04-d7be-4b25-b9ae-27cecdf3d411'||c.team_id!=='53f584e7-70a1-4b1e-b982-b815210e47d4'||
     c.project_id!==PROJECT||c.repository!=='https://github.com/'+REPO+'.git'||
     c.qualification_manifest_sha256!=='40bcc705e4517c89582f8b33841d3fc0df6a58ac9600fae09b15a5451dc6403e'||
     c.artifact_lock_sha256!=='44db740b570ea691624f0aef634988d3aee0d513ca2457bd9c42184944f60b0b'||
     !['policy_sha256','capacity_policy_sha256','artifact_intake_receipt_sha256','host_profile_source_sha256','runtime_source_sha256','helper_source_sha256','wrapper_source_sha256','unit_source_review_sha256'].every(k=>sha(c[k],64))||
     !exactFields(c.script_hashes,['u/admin/offmenu_native_validation','u/admin/offmenu_nonweb_project_checks','u/admin/foo_root_jobs'])||
     !Object.values(c.script_hashes).every(x=>sha(x,16))||!exactFields(p,PROJECTION_FIELDS)||p.version!=='offmenu-original-ordinary-source/v2'||
     !ID_FIELDS.every(k=>canonicalEqual(p[k],stage[k]))||p.identifier!==stage.identifier||p.handoff_sha256!==stage.handoff_sha256||
     !/^UIF-[1-9][0-9]*$/.test(p.identifier)||!/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(p.issue_id)||
     !/^run-(?:[a-f0-9]{16}|[0-9]{19,20})$/.test(p.run_id)||!sha(p.handoff_sha256,64)||
     !exactFields(i,PROFILE_INDEX_FIELDS)||i.version!=='offmenu-profile-selection-index/v2'||i.owner_config_sha256!==ownerConfigSHA||
     i.issue_id!==p.issue_id||i.source_run_id!==p.run_id||!['head','base','tree','source_authority_sha256'].every(k=>i[k]===p[k])||
     !exactFields(s,PROFILE_SELECTION_FIELDS)||s.version!=='offmenu-owner-validation-profile/v2'||s.source_authority_sha256!==p.source_authority_sha256)
    fail('owner-profile-transport');
  const a=p.source_authority, profile=s.profile, py=profile==='python-affected', built=profile==='edge-built-affected';
  const env=py?['2f04bdd77649912d4eaf0054a5ebbf04bcf671482322651fa97005e0fa87279b','044f534896114956718be0948d5cdff133a050a1cd7c016019f78384b86f9c55']:
    ['f465d94eab6008dbcad912fe447cd910fec2aa2ebc4df89822f4ea934cfc3739'];
  const selected=c.profiles?.[profile], test=py?pythonTest:edgeTest;
  const permitted=x=>profilePath(x)&&(py?(/^(?:src\/offmenu|tools\/data-processing|tools\/source-processing)\/.+\.py$/.test(x)||pythonTest(x)):
    (/^apps\/web\/(?:src|server|assets)\/.+\.(?:mjs|js|mts|html|css|json|svg|txt|md|webmanifest)$/.test(x)||edgeTest(x)));
  if(!['python-affected','edge-affected','edge-built-affected'].includes(profile)||
     !exactFields(selected,['environment_sha256','qualification_receipt_sha256'])||!sha(selected.qualification_receipt_sha256,64)||
     selected.environment_sha256!==s.environment_sha256||!env.includes(s.environment_sha256)||
     !exactFields(a,AUTH_FIELDS)||a.owner_id!==c.owner_id||a.issue_id!==p.issue_id||a.team_id!==c.team_id||a.project_id!==PROJECT||
     a.repository!==c.repository||a.public!==true||a.ordinary_source!==true||!sha(a.description_sha256,64)||!sortedUnique(a.paths)||
     !a.paths.every(permitted)||p.source_authority_sha256!==fingerprint(a)||!sortedUnique(p.paths)||!p.paths.every(x=>a.paths.includes(x))||
     !sortedUnique(s.test_paths)||!eq(s.test_paths,a.paths.filter(test))||!exactFields(s.test_blob_sha1,s.test_paths)||
     !Object.values(s.test_blob_sha1).every(x=>sha(x,40))||!canonicalEqual(s.test_blob_sha1,proof.tracked_test_blobs))
    fail('owner-profile-source-selection');
  const commands=py?s.test_paths.map(x=>['python3','-m','unittest','discover','-s',x.slice(0,x.lastIndexOf('/')),'-p',x.split('/').at(-1),'-v']):
    [['npm','ci','--offline','--ignore-scripts','--no-audit','--no-fund'],...(built?[['npm','run','build']]:[]),['node','--test',...s.test_paths]];
  const original=Object.fromEntries(ID_FIELDS.map(k=>[k,p[k]]));
  const key=fingerprint({version:s.version,original,owner_authority_sha256:p.source_authority_sha256,selection:s,commands});
  // Full-issue acceptance is independent incumbent owner material, not
  // inferred from source validation. Bind it to the exact v2 operation.
  const accepted=fullIssueAcceptance?.receipt;
  if(fullIssueAcceptance===undefined){
    if(binding?.project_id!==undefined||binding?.full_issue_acceptance_sha256!==undefined)
      fail('owner-profile-full-acceptance-absent');
  }else if(!exactFields(fullIssueAcceptance,['operation_key','receipt'])||fullIssueAcceptance.operation_key!==key||
    !exactFields(accepted,['version','issue_id','project_id','owner','decision','scope','evidence_id'])||
    accepted.version!==1||accepted.issue_id!==p.issue_id||accepted.project_id!==PROJECT||accepted.owner!==OWNER||
    accepted.decision!=='accepted'||accepted.scope!=='full-issue'||typeof accepted.evidence_id!=='string'||!accepted.evidence_id.trim()||
    binding?.project_id!==PROJECT||binding?.full_issue_acceptance_sha256!==fingerprint(accepted))
      fail('owner-profile-full-acceptance-original');
  if(!r||r.version!=='offmenu-validation-request/v2'||!canonicalEqual(r.identity,original)||!canonicalEqual(r.authority,p)||
     !canonicalEqual(r.selection,s)||!canonicalEqual(r.commands,commands)||r.operation_key!==key||i.operation_key!==key||
     rawFingerprint(r)!==i.request_sha256||!v||v.version!=='offmenu-validation-receipt/v2'||v.operation_key!==key||
     v.status!=='succeeded'||!['head','base','tree','repository'].every(k=>v[k]===p[k])||v.branch!==p.public_branch||
     !eq(v.source_paths,p.paths)||!canonicalEqual(v.profile_selection,s)||v.environment_sha256!==s.environment_sha256||
     v.policy_sha256!==c.policy_sha256||v.capacity_policy_sha256!==c.capacity_policy_sha256||
     v.independent!==true||v.route!=='windmill'||v.child_tree_gone!==true||v.reconcile_required!==false||
     v.executor_actor!=='foo-windmill/project_checks'||v.validator_revision!==p.base||v.source_clone_after_clean!==true||
     !['environment_observation_sha256','runtime_proof_sha256','dependencies_sha256','installed_dependency_sha256','original_receipt_sha256','cleanup_identity_sha256'].every(k=>sha(v[k],64))||
     !Array.isArray(binding?.validation_contract?.implementation_actors)||binding.validation_contract.implementation_actors.length===0||
     binding.validation_contract.implementation_actors.includes(v.executor_actor)||
     !Array.isArray(v.checks)||!eq(v.checks.map(x=>x.argv),commands)||
     !v.checks.every((x,n)=>x.id==='source-'+n&&x.required===true&&x.status==='succeeded'&&x.exit_code===0&&x.skipped===false&&sha(x.log_sha256,64))||
     !exactFields(v.outputs,p.paths)||!Object.values(v.outputs).every(x=>sha(x,64))||
     binding?.validation_operation_key!==key||binding?.policy_sha256!==c.policy_sha256||binding?.capacity_policy_sha256!==c.capacity_policy_sha256||
     binding?.validation_contract?.receipt_sha256!==fingerprint(v)||!canonicalEqual(binding?.outputs,v.outputs))
    fail('owner-profile-validation-binding');
  return {identifier:p.identifier,paths:a.paths};
}

// The incumbent owner may use the existing deterministic protected publisher
// PR branch. It is separately retained, never a replacement of the native
// original branch/run. Existing exact-native-branch owner PRs remain valid.
export function offmenuPublicBranch(stage) {
  if(stage.public_branch===undefined)return stage.branch;
  const expected='feature/'+stage.identifier.toLowerCase()+'-'+stage.head.slice(0,12);
  if(stage.public_branch!==expected)fail('original-public-branch');
  return expected;
}

// The accepted native stage may change a proper subset of the two allowed
// paths, but a real source modification and exact existing v4 paths are needed.
// Controller independently qualifies the original source validation and
// independent reviews. Do not derive those receipts or full-issue acceptance
// from a successful source run or a tracker state.
export function verifyOffmenuOwnerBinding(stage,binding) {
  return verifyOwnerBindingScope(stage,binding,stageScope(stage));
}

export function verifyOffmenuProfileBinding(stage,binding,proof,ownerConfigSHA,fullIssueAcceptance) {
  return verifyOwnerBindingScope(stage,binding,profileStageScope(stage,proof,ownerConfigSHA,binding,fullIssueAcceptance));
}

function verifyOwnerBindingScope(stage,binding,issue) {
  if (!issue || stage.identifier !== issue.identifier || stage.route_key !== 'offmenu' ||
      stage.repository !== REPO || !sha(stage.head) || !sha(stage.base) || !sha(stage.tree) ||
      stage.head === stage.base || !sha(stage.handoff_sha256,64) ||
      !sortedUnique(stage.paths) || stage.paths.some(x=>!issue.paths.includes(x)) ||
      typeof stage.run_id !== 'string' || !stage.run_id ||
      !new RegExp('^feature/'+issue.identifier.toLowerCase()+'-[a-z0-9_-]+$').test(stage.branch))
    fail('native-stage');
  const v = binding?.validation_contract;
  if (binding?.version !== 4 || binding.repository !== REPO || binding.owner !== OWNER ||
      binding.issue_id !== stage.issue_id ||
      ((binding.project_id!==undefined || binding.full_issue_acceptance_sha256!==undefined) &&
        (binding.project_id!==PROJECT || !sha(binding.full_issue_acceptance_sha256,64))) ||
      binding.head !== stage.head ||
      binding.base !== stage.base || binding.tree !== stage.tree ||
      binding.head_branch !== offmenuPublicBranch(stage) ||
      !Number.isSafeInteger(binding.pr_number) || binding.pr_number<1 ||
      !sha(binding.validation_operation_key,64) || !sha(binding.policy_sha256,64) ||
      !sha(binding.capacity_policy_sha256,64) || !v || v.version!==1 ||
      !['windmill','independent-cloud'].includes(v.route) || !eq(v.source_paths,stage.paths) ||
      !sha(v.policy_adoption_sha256,64) || !sha(v.receipt_sha256,64) ||
      (v.route==='windmill' ? v.scope_review_sha256!==null : !sha(v.scope_review_sha256,64)) ||
      binding.integration_mode!==undefined || binding.publication!==undefined)
    fail('incumbent-v4-binding');
  return structuredClone(binding);
}

export async function advanceVerifiedOffmenu({stage,binding,controller,github,linear,observe,advanceIntegration}) {
  const b = verifyOffmenuOwnerBinding(stage,binding);
  return advanceOwnerBinding({binding:b,controller,github,linear,observe,advanceIntegration});
}

export async function advanceVerifiedOffmenuProfile({stage,binding,proof,ownerConfigSHA,fullIssueAcceptance,controller,github,linear,observe,advanceIntegration}) {
  const b=verifyOffmenuProfileBinding(stage,binding,proof,ownerConfigSHA,fullIssueAcceptance);
  return advanceOwnerBinding({binding:b,controller,github,linear,observe,advanceIntegration});
}

async function advanceOwnerBinding({binding:b,controller,github,linear,observe,advanceIntegration}) {
  if (typeof advanceIntegration !== 'function' || typeof observe !== 'function')
    fail('incumbent-owner-adapters');
  const assertPr = (repository,number) => {
    if (repository!==b.repository || number!==b.pr_number) fail('foreign-pr');
  };
  // All actual effect calls originate in the original gateway, after the
  // native Controller has persisted its intent. The guard only preserves the
  // already approved scope, not a new acceptance or operating gate.
  const ownerGithub = {
    getPullRequest: async(repo,number) => { assertPr(repo,number); return github.getPullRequest(repo,number); },
    mergePullRequest: async(request) => {
      assertPr(request.repository_full_name,request.pr_number);
      if (request.expected_head_sha!==b.head || request.merge_method!=='merge')
        fail('foreign-merge');
      return github.mergePullRequest(request);
    }
  };
  const ownerLinear = {
    completeIssue: async(id,meta) => {
      if (b.project_id!==PROJECT || !sha(b.full_issue_acceptance_sha256,64) ||
          id!==b.issue_id || meta.validation_operation_key!==b.validation_operation_key ||
          !sha(meta.merge_commit_sha)) fail('foreign-settlement');
      return linear.completeIssue(id,meta);
    }
  };
  const ownerController = {
    step: async(snapshot) => {
      if (snapshot?.publisher_owner!==b.owner || snapshot.github?.repository!==b.repository ||
          snapshot.github.number!==b.pr_number) fail('foreign-observation');
      const decision = await controller.step(snapshot);
      const action = decision?.action;
      if (action?.kind==='merge-pr') {
        assertPr(action.repository,action.pr_number);
        if (action.expected_head_sha!==b.head || action.expected_base_sha!==b.base ||
            action.expected_head_branch!==b.head_branch || action.merge_method!=='merge' ||
            action.bypass_protection!==false) fail('foreign-controller-merge');
      } else if (action?.kind==='update-linear') {
        if (b.project_id!==PROJECT || !sha(b.full_issue_acceptance_sha256,64) ||
            action.issue_id!==b.issue_id || action.state!=='Done' ||
            action.validation_operation_key!==b.validation_operation_key ||
            !sha(action.merge_commit_sha)) fail('foreign-controller-settlement');
      }
      return decision;
    },
    outcome: async(kind,outcome) => {
      if (!['merge','linear'].includes(kind) ||
          !['succeeded','uncertain','refused','not-issued'].includes(outcome)) fail('foreign-effect');
      return controller.outcome(kind,outcome);
    }
  };
  return advanceIntegration({controller:ownerController,github:ownerGithub,linear:ownerLinear,
    observe, integrationMode:'issue-bound'});
}
