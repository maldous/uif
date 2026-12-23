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
  const issue = stageScope(stage);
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
