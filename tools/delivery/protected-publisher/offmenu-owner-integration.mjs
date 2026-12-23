// Owner-only composition of native verified stage and the incumbent OffMenu v4
// Controller/advanceIntegration. No credentials, observations, receipts or
// publication authority are obtained from a coding child's report. The caller
// is the existing authenticated owner, supplying the independently verified
// native stage, immutable Controller binding, existing Controller/gateway
// methods and freshly observed owner facts. This does not create a PR or claim,
// replace the incumbent validation/review contract, or change policy.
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
  const issue = ISSUES[stage?.issue_id];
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
