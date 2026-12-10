import { need, fields, sha, token, canonical, equal, digest, scopeSource } from './protocol.mjs';

// A reclaimed Author may continue only from a separately attested stopped
// immediate predecessor Author. Check immutable generation/receipt history, then let
// the normal transaction authenticate the current lease and grant as usual.
async function stoppedPredecessorGrant(a, id, body) {
  const current = body.current?.fence;
  if (current?.generation === 1) {
    need(!Object.hasOwn(body, 'stopped_predecessor'), 'normal_delivery_unexpected_predecessor');
    return null;
  }
  const stopped = body.stopped_predecessor;
  need(Number.isSafeInteger(current?.generation) && current.generation >= 2 && stopped,
    'normal_delivery_stopped_predecessor');
  fields(stopped, 'schema', 'disposition', 'fence', 'attempt_id', 'claim_request_id', 'grant_sha256',
    'admission_original_sha256', 'before_author_evidence_sha256', 'workspace_quiescence_sha256');
  need(stopped.schema === 'uif.claimed-author-stopped-completion/1' &&
    stopped.disposition === 'stopped-before-author' && token(stopped.attempt_id) &&
    token(stopped.claim_request_id) &&
    [stopped.grant_sha256, stopped.admission_original_sha256, stopped.before_author_evidence_sha256,
      stopped.workspace_quiescence_sha256].every(sha), 'normal_delivery_stopped_predecessor');
  const history = generation => {
    const row = a.row('SELECT record FROM claim_generations WHERE issue=? AND generation=?', id, generation);
    return row && JSON.parse(row.record);
  };
  const first = history(current.generation - 1);
  const second = history(current.generation);
  need(first && second && equal(first.lease.fence, stopped.fence) && equal(second.lease.fence, current) &&
    equal(stopped.fence.scope, current.scope) && equal(stopped.fence.source, current.source) &&
    stopped.fence.generation === current.generation - 1 && stopped.fence.lease_id !== current.lease_id &&
    stopped.fence.owner_session === current.owner_session && current.owner_session === a.normalDelivery.native_session &&
    first.request_id === stopped.claim_request_id && equal(first.grant.attempt_ids, [stopped.attempt_id]) &&
    stopped.attempt_id !== body.expected_attempt_id && first.grant.reconstruction_sha256 !== second.grant.reconstruction_sha256 &&
    await digest(first.grant) === stopped.grant_sha256, 'normal_delivery_reclaim_history');
  // A stopped-before-author predecessor cannot already own a normal delivery
  // candidate. Same-original replay of this current continuation stays valid.
  const continued=a.row('SELECT body FROM normal_deliveries WHERE issue=?',id);
  need(!continued || equal(JSON.parse(continued.body),body), 'normal_delivery_predecessor_already_continued');
  need(!a.row("SELECT 1 FROM review_bindings WHERE json_extract(body,'$.candidate.author_attempt_id')=?",stopped.attempt_id) &&
    !a.row('SELECT 1 FROM source_attempts WHERE attempt=? AND sealed IS NOT NULL',stopped.attempt_id),
    'normal_delivery_predecessor_candidate_present');
  const completion = a.row('SELECT completion FROM completions WHERE fence=?', canonical(stopped.fence));
  const receipt = a.row('SELECT result FROM receipts WHERE peer=? AND id=?',
    a.peerKey({ session_id: current.owner_session }), second.request_id);
  const regained = receipt && JSON.parse(receipt.result);
  need(completion && equal(JSON.parse(completion.completion), {
    fence: stopped.fence, accepted: false, receipt_sha256: await digest(stopped),
  }) && regained?.request_kind === 'uif.shared-lease.reclaim/1' && regained.request_id === second.request_id &&
    equal(regained.lease, second.lease), 'normal_delivery_reclaim_original');
  const releases=Array.from(a.sql.exec("SELECT result FROM receipts WHERE peer=? AND json_extract(result,'$.request_kind')=? AND json_extract(result,'$.completion.fence.lease_id')=?",
    a.peerKey({session_id:current.owner_session}),'uif.shared-lease.release/3',stopped.fence.lease_id));
  need(releases.length===1 && equal(JSON.parse(releases[0].result).completion,JSON.parse(completion.completion)),
    'normal_delivery_reclaim_release');
  return second.grant;
}

// This separate Control action preserves ordinary /v1/grant revocation.
export async function continueNormalDelivery(a, path, body, peer) {
  need(peer.role === 'control' && peer.session_id===a.normalDelivery.control_session, 'peer_role_not_granted', 403);
  fields(body, 'request_id', 'previous_sha256', 'grant', 'current', 'expected_attempt_id',
    'candidate_sha256', 'candidate', 'approval_sha256', 'author_terminal_sha256', 'stage_attempts',
    ...(Object.hasOwn(body, 'stopped_predecessor') ? ['stopped_predecessor'] : []));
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
  const reclaimedGrant = await stoppedPredecessorGrant(a, id, body);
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
    need(equal(lease, body.current) && f.owner_session===a.normalDelivery.native_session &&
      (f.generation === 1 || (f.generation >= 2 && equal(reclaimedGrant, old))) && row.attempt === body.expected_attempt_id &&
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
    need(row && body.installation_sha256===a.realm,'normal_delivery_original_unbound');
    return row.issue;
  }
  const terminalRoute=['/v1/attest','/v1/completion/read','/v1/release'].includes(path);
  const terminalCompletion=path==='/v1/attest' ? body.fact?.completion : body.completion;
  if (path==='/v1/attest') {
    need(peer.role==='control' && body.fact?.kind==='completion' && terminalCompletion?.accepted===true &&
      sha(terminalCompletion.receipt_sha256),'normal_delivery_accepted_completion');
  }
  const terminalFence=terminalRoute ? (body.current?.fence || terminalCompletion?.fence) : null;
  let scope=terminalFence?.scope || body.current?.fence?.scope || body.fence?.scope || body.grant?.scope || body.scope;
  let source=terminalFence?.source || body.current?.fence?.source || body.fence?.source || body.grant?.source || body.source;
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
  const original=JSON.parse(selected.body), f=terminalFence || body.current?.fence || body.fence;
  need(equal(f,original.current.fence),'normal_delivery_lineage_changed');
  if (terminalRoute) {
    need((path==='/v1/attest' ? peer.role==='control' : peer.role==='native'),
      'peer_role_not_granted',403);
    const claim=a.row('SELECT * FROM claims WHERE issue=?',id);
    need(claim && claim.attempt===original.grant.attempt_ids[2] &&
      equal(JSON.parse(claim.lease).fence,f),'normal_delivery_final_publish_required');
    const saved=a.row('SELECT completion FROM completions WHERE fence=?',canonical(f));
    const completion=saved ? JSON.parse(saved.completion) : null;
    if (path==='/v1/release') need(terminalCompletion?.accepted===true && completion &&
      equal(completion,terminalCompletion),'normal_delivery_completion_unverified');
    // Read/release of an already authenticated completion is reconciliation,
    // not a new provider entitlement. Expiry must not strand a known outcome.
    if (claim.state==='active') a.ownerFence(f.owner_session,f,path==='/v1/attest');
    else need(claim.state==='released' && path!=='/v1/attest' && completion?.accepted===true &&
      (path==='/v1/completion/read' || equal(completion,terminalCompletion)),
      'normal_delivery_terminal_not_current');
    return id;
  }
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
      !['/v1/grant','/v1/claim','/v1/claim/attempt','/v1/review/bind','/v1/attempt/attest','/v1/attest','/v1/release'].includes(path)) return;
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
