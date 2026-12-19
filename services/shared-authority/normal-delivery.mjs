import { need, fields, sha, token, uint, canonical, equal, digest, identity, scopeSource } from './protocol.mjs';

const stoppedRead = '/v1/ordinary/delivery/stopped-author/read';
const stoppedAttest = '/v1/ordinary/delivery/stopped-author/attest';
const stoppedRelease = '/v1/ordinary/delivery/stopped-author/release';
const stoppedReleaseOriginal = '/v1/ordinary/delivery/stopped-author/release-original';
export const isStoppedAuthorRelease = path => path === stoppedRelease || path === stoppedReleaseOriginal;
const stoppedSchema = 'uif.claimed-author-stopped-completion/1';
export const isStoppedAuthorRoute = path => path === stoppedRead || path === stoppedAttest;

function stoppedMount(a, peer) {
  const m = a.stoppedAuthor, b = m?.binding;
  need(normalDeliverySelected(a) && b && b.installation_sha256 === a.realm &&
    b.control_session === a.normalDelivery.control_session &&
    b.fence?.owner_session === a.normalDelivery.native_session &&
    b.fence.generation === 1 && sha(b.scope_sha256) && sha(b.admission_original_sha256) &&
    [m.readControl, m.readNative, m.readWorkspace].every(fn => typeof fn === 'function') &&
    new Set([m.readControl, m.readNative, m.readWorkspace]).size === 3,
    'stopped_author_unbound', 503);
  if (peer !== undefined)
    need(peer.role === 'control' && peer.session_id === b.control_session &&
      peer.session_id !== b.fence.owner_session, 'peer_role_not_granted', 403);
  return m;
}

// This separate Control action preserves ordinary /v1/grant revocation.
export async function continueNormalDelivery(a, path, body, peer) {
  need(peer.role === 'control' && peer.session_id===a.normalDelivery.control_session, 'peer_role_not_granted', 403);
  fields(body, 'request_id', 'previous_sha256', 'grant', 'current', 'expected_attempt_id',
    'candidate_sha256', 'candidate', 'approval_sha256', 'author_terminal_sha256', 'stage_attempts');
  const g = body.grant;
  fields(g, 'scope', 'source', 'sessions', 'attempt_ids', 'reconstruction_sha256', 'valid_until',
    'allow_comments', 'allow_uploads', 'allow_provider', 'review_of', 'result_retention');
  const project = scopeSource(a.c, g.scope, g.source);
  need(project.project === 'UIF' && sha(body.previous_sha256) && sha(body.candidate_sha256) &&
    sha(body.approval_sha256) && sha(body.author_terminal_sha256) && token(body.expected_attempt_id) &&
    Array.isArray(body.stage_attempts) && body.stage_attempts.length === 3 &&
    equal(body.stage_attempts.map(x => x[0]), ['investigate','independent-review','publish']) &&
    body.stage_attempts.every(x => Array.isArray(x) && x.length === 2 && token(x[1])) &&
    equal(g.attempt_ids, body.stage_attempts.map(x => x[1])) && new Set(g.attempt_ids).size === 3 &&
    g.attempt_ids[0] === body.expected_attempt_id &&
    equal(g.review_of, {[g.attempt_ids[1]]:g.attempt_ids[0]}) &&
    g.allow_comments === true && g.allow_uploads === false && g.allow_provider === true,
    'normal_delivery_scope', 400);
  const id = g.scope.key.workspace_id + ':' + g.scope.key.issue_id;
  need(await digest(body.candidate) === body.candidate_sha256 &&
    body.candidate?.binding?.issue_id === g.scope.key.issue_id &&
    body.candidate?.binding?.repo === g.source.repository &&
    body.candidate?.binding?.base === g.source.branch &&
    body.candidate?.binding?.integration_baseline === g.source.base &&
    body.candidate?.author_attempt_id === body.expected_attempt_id &&
    body.candidate?.author_terminal_sha256 === body.author_terminal_sha256, 'normal_delivery_candidate');
  const grantSHA = await digest(g);
  const prior = a.row('SELECT body FROM grants WHERE issue=?', id)?.body;
  const old = prior && JSON.parse(prior);
  const priorSHA = old && await digest(old);
  const evidenceSHA = old?.result_retention && await digest({
    original_evidence:old.result_retention.evidence_sha256, candidate_sha256:body.candidate_sha256});
  return a.receipt(peer, body.request_id, path, body, () => {
    need(prior && priorSHA === body.previous_sha256 &&
      a.row('SELECT body FROM grants WHERE issue=?', id)?.body === prior, 'normal_delivery_preimage_changed');
    const f = body.current?.fence;
    need(f && typeof f === 'object', 'normal_delivery_fence');
    const {lease,row} = a.ownerFence(f.owner_session, f);
    need(equal(lease, body.current) && f.owner_session===a.normalDelivery.native_session && f.generation === 1 && row.attempt === body.expected_attempt_id &&
      equal(f.scope,g.scope) && equal(f.source,g.source) &&
      equal(old.scope,g.scope) && equal(old.source,g.source) &&
      equal(old.sessions,g.sessions) && old.sessions.length === 1 && old.sessions[0] === f.owner_session &&
      equal(old.attempt_ids,[body.expected_attempt_id]) && Object.keys(old.review_of).length === 0 &&
      !old.fresh_assessment && old.allow_comments === false && old.allow_uploads === false && old.allow_provider &&
      old.reconstruction_sha256 === g.reconstruction_sha256 && old.valid_until === g.valid_until &&
      old.result_retention?.max_retained_results === 1 &&
      g.result_retention?.max_retained_results === 3 &&
      g.result_retention.max_response_bytes === old.result_retention.max_response_bytes &&
      equal(g.result_retention.readers,old.result_retention.readers) &&
      g.result_retention.evidence_sha256 === evidenceSHA, 'normal_delivery_original_changed');
    a.reconciled(g.scope);
    need(!a.row('SELECT 1 FROM attempts WHERE id=?',g.attempt_ids[1]) &&
      !a.row('SELECT 1 FROM attempts WHERE id=?',g.attempt_ids[2]), 'normal_delivery_attempt_consumed');
    a.put('INSERT INTO grants VALUES (?,?) ON CONFLICT(issue) DO UPDATE SET body=excluded.body',id,canonical(g));
    a.put('INSERT INTO next_attempts VALUES (?,?,?)',canonical(f),g.attempt_ids[0],g.attempt_ids[1]);
    a.put('INSERT INTO normal_deliveries VALUES (?,?,?,?)',id,peer.session_id,body.request_id,canonical(body));
    a.stamp('normal-delivery',id);
    return {grant_sha256:grantSHA};
  });
}

// Receiver standing edition asks this guard before forwarding any newly
// enabled generic route. It never changes another issue's admission.
export async function normalDeliveryScope(a,path,body,peer) {
  need(normalDeliverySelected(a),'normal_delivery_edition_unselected',503);
  need((peer.role==='native' && peer.session_id===a.normalDelivery.native_session) ||
    (peer.role==='control' && peer.session_id===a.normalDelivery.control_session),'normal_delivery_selected_owner',403);
  if (isStoppedAuthorRelease(path)) {
    stoppedReleaseMount(a, path, body, peer);
    return null;
  }
  if (isStoppedAuthorRoute(path)) {
    stoppedMount(a, peer);
    return null; // The disposition reserves its original inside the completion transaction.
  }
  if (path === '/v1/ordinary/delivery/continue' || path === '/v1/ordinary/delivery/read' || path === '/v1/ordinary/delivery/current' || path === '/v1/ordinary/delivery/original' || path === '/v1/ordinary/delivery/initial-original') return null;
  if (path === '/v1/transition/original') {
    const continued=a.row('SELECT issue FROM normal_deliveries WHERE control_session=? AND request_id=?',
      body.session_id,body.request_id);
    const reserved=a.row('SELECT * FROM normal_delivery_receipts WHERE peer=? AND id=?',body.session_id,body.request_id);
    if (reserved) {
      const recorded=a.row('SELECT fingerprint FROM receipts WHERE peer=? AND id=?',a.realm+':'+body.session_id,body.request_id);
      need(!recorded || recorded.fingerprint===reserved.fingerprint,'normal_delivery_request_collision');
    }
    const row=continued || reserved;
    // Control probes before retaining its intent. Only confirm absence for the
    // mounted fence. Never forward an unreserved lookup to the generic reader.
    if (!row && a.stoppedAuthor && peer.role === 'control' && body.session_id === peer.session_id &&
        body.installation_sha256 === a.realm) {
      const {fence} = stoppedMount(a, peer).binding;
      fields(body, 'installation_sha256', 'session_id', 'request_id');
      if (body.request_id === await digest({schema: stoppedSchema, fence}) && a.commissioned()) {
        need(!a.row('SELECT 1 FROM receipts WHERE peer=? AND id=?', a.peerKey(peer), body.request_id),
          'normal_delivery_request_collision');
        need(false, 'original_transition_absent', 404);
      }
    }
    need(row && body.installation_sha256===a.realm,'normal_delivery_original_unbound');
    return row.issue;
  }
  let scope=body.current?.fence?.scope || body.fence?.scope || body.grant?.scope || body.scope;
  let source=body.current?.fence?.source || body.fence?.source || body.grant?.source || body.source;
  need(scope && source && scopeSource(a.c,scope,source).project==='UIF','normal_delivery_project');
  const id=scope.key.workspace_id+':'+scope.key.issue_id;
  if (path==='/v1/grant') {
    const g=body.grant;
    need(peer.role==='control' && body.previous_sha256===null && g.attempt_ids?.length===1 &&
      g.sessions?.length===1 && g.sessions[0]===a.normalDelivery.native_session && g.allow_provider===true && g.allow_comments===false && g.allow_uploads===false &&
      Object.keys(g.review_of??{}).length===0 && !g.fresh_assessment,'normal_delivery_initial_grant');
    return id;
  }
  if (path==='/v1/claim' || path==='/v1/claim/observe') {
    need(peer.role==='native' && sha(body.expected_grant_sha256),'normal_delivery_protected_claim');
    return id; // The original protected claim handler authenticates the complete fingerprint.
  }
  const selected=a.row('SELECT body FROM normal_deliveries WHERE issue=?',id);
  need(selected,'normal_delivery_lineage_absent');
  const original=JSON.parse(selected.body), f=body.current?.fence || body.fence;
  need(equal(f,original.current.fence),'normal_delivery_lineage_changed');
  a.ownerFence(f.owner_session,f);
  if (path==='/v1/claim/attempt') {
    const attempts=original.grant.attempt_ids;
    need((body.expected_attempt_id===attempts[0] && body.attempt_id===attempts[1]) ||
      (body.expected_attempt_id===attempts[1] && body.attempt_id===attempts[2]),'normal_delivery_stage_changed');
  } else if (path==='/v1/review/bind') {
    need(body.candidate?.author_attempt_id===original.expected_attempt_id &&
      body.candidate?.review_attempt_id===original.grant.attempt_ids[1] &&
      body.candidate?.candidate_tree===original.candidate.candidate_tree &&
      equal(body.candidate?.source,original.grant.source),'normal_delivery_review_changed');
  } else if (path==='/v1/review/read') {
    need(body.author_attempt_id===original.expected_attempt_id &&
      body.review_attempt_id===original.grant.attempt_ids[1],'normal_delivery_review_changed');
  } else if (path==='/v1/attempt/attest') {
    need(body.previous===original.grant.attempt_ids[1] && body.successor===original.grant.attempt_ids[2],
      'normal_delivery_terminal_changed');
  } else need(false,'normal_delivery_route_unbound');
  return id;
}

export async function readNormalDelivery(a,body,peer) {
  need(peer.role==='native' && peer.session_id===a.normalDelivery.native_session,'peer_role_not_granted',403);
  fields(body,'installation_sha256','control_request_id','issue_id');
  need(body.installation_sha256===a.realm && token(body.control_request_id),'normal_delivery_original_unbound');
  const records=a.sql.exec('SELECT body FROM normal_deliveries WHERE request_id=?',body.control_request_id);
  const rows=Array.from(records);
  need(rows.length===1,'normal_delivery_original_unbound');
  const original=JSON.parse(rows[0].body), f=original.current.fence;
  need(f.scope.key.issue_id===body.issue_id && f.owner_session===peer.session_id,'normal_delivery_original_unbound');
  a.owner(peer,f);
  return {grant_sha256:await digest(original.grant)};
}

export async function readNormalCurrent(a,body,peer) {
  need(peer.role==='control' && peer.session_id===a.normalDelivery.control_session,'peer_role_not_granted',403);
  fields(body,'scope','source','original_grant_sha256');
  need(scopeSource(a.c,body.scope,body.source).project==='UIF' && sha(body.original_grant_sha256),
    'normal_delivery_project');
  const id=body.scope.key.workspace_id+':'+body.scope.key.issue_id;
  const row=a.row('SELECT * FROM claims WHERE issue=?',id);
  need(row,'normal_delivery_claim_absent');
  const lease=JSON.parse(row.lease), f=lease.fence;
  need(equal(f.scope,body.scope) && equal(f.source,body.source),'normal_delivery_scope');
  need(f.owner_session===a.normalDelivery.native_session,'normal_delivery_selected_owner');
  a.ownerFence(f.owner_session,f);
  const history=a.row('SELECT record FROM claim_generations WHERE issue=? AND generation=?',id,f.generation);
  need(history && await digest(JSON.parse(history.record).grant)===body.original_grant_sha256,
    'normal_delivery_predecessor');
  return {project:'UIF',attempt_id:row.attempt,lease};
}

export function normalDeliverySelected(a) {
  const p=a.normalDelivery;
  return p && typeof p==='object' && !Array.isArray(p) &&
    Object.keys(p).sort().join(',')==='control_session,installation_sha256,native_session,release_sha256,schema' &&
    p.schema==='uif.foo-normal-delivery-standing/1' && p.installation_sha256===a.realm && sha(p.release_sha256) && p.release_sha256===a.normalDeliveryReleaseSHA &&
    Object.values(a.c.peers).some(x=>x.role==='native' && x.session_id===p.native_session) &&
    Object.values(a.c.peers).some(x=>x.role==='control' && x.session_id===p.control_session);
}

export async function readNormalOriginal(a,body,peer) {
  need(peer.role==='control' && peer.session_id===a.normalDelivery.control_session,'peer_role_not_granted',403);
  fields(body,'scope','source','control_request_id','original_grant_sha256');
  need(scopeSource(a.c,body.scope,body.source).project==='UIF' && token(body.control_request_id) &&
    sha(body.original_grant_sha256),'normal_delivery_scope');
  const id=body.scope.key.workspace_id+':'+body.scope.key.issue_id;
  const kept=a.row('SELECT body FROM normal_deliveries WHERE issue=?',id);
  if (kept) {
    const original=JSON.parse(kept.body);
    need(original.request_id===body.control_request_id && original.previous_sha256===body.original_grant_sha256 &&
      equal(original.grant.source,body.source),'normal_delivery_original_changed');
    return {grant_sha256:await digest(original.grant)};
  }
  const grant=a.row('SELECT body FROM grants WHERE issue=?',id);
  need(grant && await digest(JSON.parse(grant.body))===body.original_grant_sha256,'normal_delivery_predecessor');
  const row=a.row('SELECT lease FROM claims WHERE issue=?',id);
  need(row,'normal_delivery_claim_absent');
  const f=JSON.parse(row.lease).fence;
  need(f.owner_session===a.normalDelivery.native_session && equal(f.source,body.source),'normal_delivery_selected_owner');
  a.ownerFence(f.owner_session,f);
  // An unrelated Control receipt with the proposed ID is never disclosed.
  // The eventual mutation's normal receipt CAS will refuse that collision.
  return null;
}

export async function reserveNormalDeliveryOriginal(a,issue,path,body,peer) {
  if (!issue || typeof body.request_id!=='string' ||
      !['/v1/grant','/v1/claim','/v1/claim/attempt','/v1/review/bind','/v1/attempt/attest'].includes(path)) return;
  const fingerprint=await digest({path,body});
  a.store.transactionSync(()=>{
    const recorded=a.row('SELECT fingerprint FROM receipts WHERE peer=? AND id=?',a.peerKey(peer),body.request_id);
    need(!recorded || recorded.fingerprint===fingerprint,'normal_delivery_request_collision');
    const prior=a.row('SELECT * FROM normal_delivery_receipts WHERE peer=? AND id=?',peer.session_id,body.request_id);
    need(!prior || (prior.issue===issue && prior.fingerprint===fingerprint),'normal_delivery_request_collision');
    if (!prior) a.put('INSERT INTO normal_delivery_receipts VALUES (?,?,?,?)',peer.session_id,body.request_id,issue,fingerprint);
  });
}

export async function readNormalInitialOriginal(a,body,peer) {
  need(peer.role==='control' && peer.session_id===a.normalDelivery.control_session,'peer_role_not_granted',403);
  fields(body,'original');
  const o=body.original, g=o?.grant;
  need(o && typeof o==='object' && o.previous_sha256===null && token(o.request_id) &&
    g && scopeSource(a.c,g.scope,g.source).project==='UIF' && g.sessions?.length===1 &&
    g.sessions[0]===a.normalDelivery.native_session && g.attempt_ids?.length===1 &&
    !g.allow_comments && !g.allow_uploads && g.allow_provider && !g.fresh_assessment &&
    Object.keys(g.review_of??{}).length===0,'normal_delivery_initial_original');
  const id=g.scope.key.workspace_id+':'+g.scope.key.issue_id;
  const reserved=a.row('SELECT * FROM normal_delivery_receipts WHERE peer=? AND id=?',peer.session_id,o.request_id);
  if (reserved) {
    need(reserved.issue===id && reserved.fingerprint===await digest({path:'/v1/grant',body:o}),
      'normal_delivery_request_collision');
    const receipt=a.row('SELECT result FROM receipts WHERE peer=? AND id=?',a.peerKey(peer),o.request_id);
    if (receipt) {
      const recorded=a.row('SELECT fingerprint FROM receipts WHERE peer=? AND id=?',a.peerKey(peer),o.request_id);
      need(recorded?.fingerprint===reserved.fingerprint,'normal_delivery_request_collision');
    }
    return receipt ? JSON.parse(receipt.result) : {reserved:true};
  }
  need(!a.row('SELECT 1 FROM grants WHERE issue=?',id) && !a.row('SELECT 1 FROM claims WHERE issue=?',id),
    'normal_delivery_initial_original_unknown');
  return null;
}

// The owner supplies synchronous, independently authenticated readers scoped
// to one retained original. No reader takes a request or a caller-selected path.
function stoppedSnapshot(a, peer) {
  const m = stoppedMount(a, peer);
  const control = m.readControl(), native = m.readNative(), quiet = m.readWorkspace();
  need(control?.source_verified === true && native?.provider_sent === false &&
    native.launch_count === 0 && quiet?.writer?.isolated === true && quiet.writer.quiescent === true,
    'stopped_author_evidence_unverified');
  return canonical({binding: m.binding, control, native, quiet});
}

// Reconstruct the Python admission, no-start and workspace digests from the
// enrolled originals. The Control intent is compared only after reconstruction.
async function stoppedEvidence(a, {binding, control, native, quiet}) {
  const {fence, scope_sha256, admission_original_sha256, workspace_observer} = binding;
  const {scope, source, owner_session, coordinator_epoch} = fence;
  const {original, admission} = control, g = original?.grant;
  const {project} = scopeSource(a.c, scope, source);
  need(token(project) && source.branch === 'develop' && equal(control.source, source) && equal(g?.source, source) &&
    equal(g.scope, scope) && token(original.request_id) && original.previous_sha256 === null &&
    equal(g.sessions, [owner_session]) && g.attempt_ids?.length === 1 && token(g.attempt_ids[0]) &&
    g.allow_provider === true && g.allow_comments === false && g.allow_uploads === false &&
    equal(g.review_of, {}) && !Object.hasOwn(g, 'fresh_assessment') &&
    g.result_retention?.max_retained_results === 1 && equal(g.result_retention.readers, [owner_session]),
    'stopped_author_grant_changed');
  const attempt_id = g.attempt_ids[0], grant_sha256 = await digest(g);
  const authority = identity(a.c, {role: 'native', session_id: owner_session});
  const claim_request_id = await digest({claim: scope, recovery: g.reconstruction_sha256,
    authority, epoch: coordinator_epoch});
  const request = {scope, source, request_id: claim_request_id, expected_coordinator_epoch: coordinator_epoch,
    reconstruction_sha256: g.reconstruction_sha256};
  const claim = {...request, attempt_id, expected_grant_sha256: grant_sha256};
  const {writer, observer, workspace_sha256} = quiet;
  const {isolated, quiescent, ...record} = writer;
  need(admission?.project === project && equal(admission.assignment, {
    scope, source, scope_sha256, expected_coordinator_epoch: coordinator_epoch,
    reconstruction_sha256: g.reconstruction_sha256, attempts: [attempt_id], previous: null,
    previous_completion_sha256: null, first_intent_sha256: null, expected_grant_sha256: grant_sha256,
  }) && native.claim_request_id === claim_request_id, 'stopped_author_assignment_changed');
  fields(observer, 'observer_id', 'session_id', 'deployment_sha256', 'policy_sha256');
  fields(record, 'author_original_sha256', 'workspace', 'workspace_directory', 'writer_invocation',
    'writer_namespace', 'publisher_namespace');
  need(equal(observer, workspace_observer) && token(observer.observer_id) && token(observer.session_id) &&
    sha(observer.deployment_sha256) && sha(observer.policy_sha256) &&
    ![owner_session, binding.control_session].includes(observer.session_id) &&
    sha(workspace_sha256) && record.author_original_sha256 === admission_original_sha256 &&
    record.workspace === admission.workspace && record.workspace?.startsWith('/') &&
    equal(record.workspace_directory, admission.workspace_directory) &&
    Array.isArray(record.workspace_directory) && record.workspace_directory.length === 2 &&
    [...record.workspace_directory, record.writer_namespace, record.publisher_namespace].every(v => uint(v) && v > 0) &&
    record.writer_namespace !== record.publisher_namespace &&
    typeof record.writer_invocation === 'string' && record.writer_invocation.length > 0,
    'stopped_author_workspace_unverified');
  const admission_sha256 = await digest({project: admission.project, identifier: admission.issue_identifier,
    assignment: admission.assignment, workspace: admission.workspace, directory: admission.workspace_directory,
    paths: admission.approved_paths, placement_sha256: admission.placement_sha256});
  const saved = {schema: 'uif.author-only-admission/1', admission_sha256, fence, baseline_sha256: workspace_sha256};
  need(native.admission_original === canonical(saved) && await digest(saved) === admission_original_sha256,
    'stopped_author_admission_changed');
  const proof = {schema: 'uif.native-author-only-no-start/1', attempt_id, fence, workspace: admission.workspace,
    candidate_sha256: workspace_sha256, no_start: 'confirmed-not-invoked', successor: null};
  if (native.no_start_original !== canonical(proof)) proof.no_start = 'no-route';
  need(native.no_start_original === canonical(proof), 'stopped_author_no_start_unverified');
  const stopped = {schema: stoppedSchema, disposition: 'stopped-before-author', fence, attempt_id,
    claim_request_id, grant_sha256, admission_original_sha256,
    before_author_evidence_sha256: await digest(proof),
    workspace_quiescence_sha256: await digest({observer, writer: record, workspace_sha256, quiescent})};
  return {stopped, claim, original, project, requestSHA: await digest({kind: 'uif.shared-lease.claim/3',
    request: {...request, authority}})};
}

export async function stoppedAuthorAction(a, path, body, peer, { readOnly = false } = {}) {
  need(!readOnly || path === stoppedRead, 'stopped_author_read_only', 403);
  const mount = stoppedMount(a, peer);
  if (mount.permits !== undefined)
    need(typeof mount.permits === 'function' && mount.permits(path, body) === true,
      'stopped_author_enrollment_request', 403);
  const snapshot = stoppedSnapshot(a, peer), evidence = JSON.parse(snapshot);
  const {stopped, claim, original, project, requestSHA} = await stoppedEvidence(a, evidence);
  const {fence, attempt_id, claim_request_id, grant_sha256} = stopped;
  const {scope, owner_session} = fence, key = canonical(fence);
  const issue = scope.key.workspace_id + ':' + scope.key.issue_id;
  const {lease} = a.ownerFence(owner_session, fence, false);
  const request_id = await digest({schema: stoppedSchema, fence});
  const intent = {installation_sha256: a.realm, session_id: peer.session_id, request_id,
    lease, stopped_predecessor: stopped};
  const hint = {project, issue_id: scope.key.issue_id, scope_sha256: evidence.binding.scope_sha256};
  need(isStoppedAuthorRoute(path) && equal(body, path === stoppedRead ? hint : intent),
    'stopped_author_original_changed');
  const completion = {fence, accepted: false, receipt_sha256: await digest(stopped)};
  const fact = {kind: 'completion', completion}, factId = await digest(fact);
  const fingerprint = await digest({path: stoppedAttest, body: intent});
  const grantFP = await digest({path: '/v1/grant', body: original});
  const claimFP = await digest({path: '/v1/claim', body: claim});
  const reportId = await digest({attempt: attempt_id, issue: scope.key.issue_id,
    slot: '_publish_run_report', kind: 'comment'});
  const reservation = (session, id) => a.row(
    'SELECT issue,fingerprint FROM normal_delivery_receipts WHERE peer=? AND id=?', session, id);
  function requireOriginal(session, id, fp, result) {
    const reserved = reservation(session, id);
    need(reserved?.issue === issue && reserved.fingerprint === fp &&
      equal(a.originalReceipt({session_id: session}, id, fp), result), 'stopped_author_original_unverified');
  }
  // Hashing is async. Repeat all mutable reads under the synchronous receipt
  // transaction, including on replay. No live-grant or renewal path is used.
  function verify(previous) {
    need(stoppedSnapshot(a, peer) === snapshot, 'stopped_author_evidence_changed');
    a.live(peer);
    const current = a.ownerFence(owner_session, fence, false);
    const first = a.retainedHistoricalCompletionClaim(fence, attempt_id, claim_request_id);
    need(a.commissioned() && a.authorized('grant', issue) &&
      equal(first.grant, original.grant) &&
      a.row('SELECT body FROM grants WHERE issue=?', issue)?.body === canonical(first.grant) &&
      current.row.attempt === attempt_id && equal(current.lease, lease) &&
      uint(first.lease.expires_at) && first.lease.expires_at > 0 && uint(lease.expires_at) &&
      first.lease.expires_at <= lease.expires_at && lease.expires_at <= first.grant.valid_until &&
      lease.expires_at <= a.clock(), 'stopped_author_current_original');
    requireOriginal(peer.session_id, original.request_id, grantFP, {grant_sha256});
    requireOriginal(owner_session, claim_request_id, claimFP, {request_kind: 'uif.shared-lease.claim/3',
      request_id: claim_request_id, request_sha256: requestSHA, lease: first.lease});
    a.historicalReportAbsent(fence, reportId);
    need(!a.row(`SELECT 1 FROM effects WHERE issue=? OR attempt=?
      UNION ALL SELECT 1 FROM provider_results WHERE issue=?
      UNION ALL SELECT 1 FROM source_attempts WHERE attempt=? OR fence=?
      UNION ALL SELECT 1 FROM next_attempts WHERE fence=?
      UNION ALL SELECT 1 FROM review_bindings WHERE attempt=?
      UNION ALL SELECT 1 FROM recovery_entries WHERE fence=?
      UNION ALL SELECT 1 FROM assessment_dispatch WHERE issue=?
      UNION ALL SELECT 1 FROM claim_generations WHERE issue=? AND generation<>1
      UNION ALL SELECT 1 FROM historical_completions WHERE fence=?
      UNION ALL SELECT 1 FROM normal_deliveries WHERE issue=? OR (control_session=? AND request_id=?)
      LIMIT 1`, issue, attempt_id, issue, attempt_id, key, key, attempt_id, key, issue, issue, key,
    issue, peer.session_id, request_id), 'stopped_author_conflicting_work');
    const saved = a.row('SELECT completion FROM completions WHERE fence=?', key);
    const reserved = reservation(peer.session_id, request_id);
    if (previous !== undefined) {
      need(equal(previous, {completion}) && saved?.completion === canonical(completion) &&
        reserved?.issue === issue && reserved.fingerprint === fingerprint, 'stopped_author_receipt_changed');
      a.fact(factId, fact);
    } else {
      need(!saved && !reserved && !a.row('SELECT 1 FROM facts WHERE id=?', factId),
        'stopped_author_conflicting_original');
    }
  }
  if (path === stoppedRead) {
    return a.store.transactionSync(() => {
      verify(a.originalReceipt(peer, request_id, fingerprint));
      return {claim: {project, attempt_id, lease}, state: 'active', claim_request_id, grant_sha256};
    });
  }
  return a.receipt(peer, request_id, path, intent, () => {
    verify();
    a.put('INSERT INTO completions VALUES (?,?)', key, canonical(completion));
    a.put('INSERT INTO facts VALUES (?,?)', factId, canonical(fact));
    a.stamp('fact', factId);
    a.put('INSERT INTO normal_delivery_receipts VALUES (?,?,?,?)', peer.session_id, request_id, issue, fingerprint);
    return {completion};
  }, false, verify);
}


function stoppedReleaseMount(a, path, body, peer) {
  const mount = stoppedMount(a);
  need(peer.role === 'native' && peer.session_id === mount.binding.fence.owner_session,
    'peer_role_not_granted', 403);
  need(typeof mount.permits === 'function' && mount.permits(path, body) === true,
    'stopped_author_enrollment_request', 403);
  return mount.binding;
}

export async function stoppedAuthorReleaseAction(a, path, body, peer, {readOnly = false} = {}) {
  need(!readOnly || path === stoppedReleaseOriginal, 'stopped_author_read_only', 403);
  const binding = stoppedReleaseMount(a, path, body, peer);
  const {fence, control_session: control} = binding;
  fields(body, 'request_id', 'completion');
  fields(body.completion, 'fence', 'accepted', 'receipt_sha256');
  need(body.completion.accepted === false && equal(body.completion.fence, fence) &&
      sha(body.completion.receipt_sha256) && body.request_id === await digest({release: body.completion}),
    'stopped_author_release_original');
  const operation = await digest({schema: stoppedSchema, fence});
  const issue = fence.scope.key.workspace_id + ':' + fence.scope.key.issue_id;
  function verifyRelease() {
    stoppedReleaseMount(a, path, body, peer);
    const selected = a.row('SELECT issue,fingerprint FROM normal_delivery_receipts WHERE peer=? AND id=?',
      control, operation);
    const proved = selected?.issue === issue &&
      a.originalReceipt({session_id: control}, operation, selected.fingerprint);
    need(proved && equal(proved, {completion: body.completion}),
      'stopped_author_release_unattested', 409);
  }
  if (path === stoppedReleaseOriginal) {
    const fingerprint = await digest({path:'/v1/release', body});
    return a.store.transactionSync(() => {
      verifyRelease();
      const receipt = a.originalReceipt(peer, body.request_id, fingerprint);
      need(receipt !== undefined, 'original_transition_absent', 404);
      return receipt;
    });
  }
  // Use the existing release transaction and recheck provenance within its
  // apply/replay callback after asynchronous hashes, under the receipt lock.
  return a.transition('/v1/release', body, peer, undefined, verifyRelease);
}
