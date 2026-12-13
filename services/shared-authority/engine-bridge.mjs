import { DatabaseSync } from 'node:sqlite';
import { createInterface } from 'node:readline';
import { Authority } from './authority.mjs';
import { normalDeliveryScope, reserveNormalDeliveryOriginal } from './normal-delivery.mjs';
import { Refusal, json } from './protocol.mjs';
import { fstatSync, readFileSync, statSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';
import { canonical, digest } from './protocol.mjs';
import { bindStoppedAuthorEnrollment } from './stopped-author-enrollment.mjs';
import { bindLocalLinear } from './local-linear-binding.mjs';
process.umask(0o077);
const [dbPath, configPath, retirementFD, retirementInstallation] = process.argv.slice(2);
const {configuration, trust, local_effects, normal_delivery} = JSON.parse(readFileSync(configPath,'utf8'));
const retirementPath = process.env.UIF_FOO_RETIREMENT_FENCE;
const retirementSHA = process.env.UIF_FOO_RETIREMENT_FENCE_SHA256;
const retirementEnrolled = [retirementPath, retirementSHA, retirementFD, retirementInstallation]
  .some(value => value !== undefined);
if (retirementEnrolled) {
  if (!retirementPath || !/^[a-f0-9]{64}$/.test(retirementSHA) || !/^[1-9][0-9]*$/.test(retirementFD) ||
      Number(retirementFD) < 3 || retirementInstallation !== await digest({ configuration, trust: trust ?? null }))
    throw new Error('retirement fence engine enrollment');
  // Keep the inherited descriptor open so the receiver's death cannot
  // release its in-flight shared flock before the engine finishes or exits.
  const held = fstatSync(Number(retirementFD), { bigint: true });
  const enrolled = statSync(retirementPath, { bigint: true });
  if (!held.isFile() || held.dev !== enrolled.dev || held.ino !== enrolled.ino)
    throw new Error('retirement fence engine identity');
}
const db = new DatabaseSync(dbPath);
db.exec('PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL');
const storage = {
  sql:{exec(sql,...args){return db.prepare(sql).all(...args.map(x=>x instanceof ArrayBuffer ? new Uint8Array(x):x));}},
  transactionSync(fn) {
    db.exec('BEGIN IMMEDIATE');
    try { const value=fn(); db.exec('COMMIT'); return value; }
    catch (e) { db.exec('ROLLBACK'); throw e; }
  },
  async sync(){},
};
const normalMembers=['authority.mjs','normal-delivery.mjs','receiver.py','foo_normal_delivery_pins.py',
  'engine-bridge.mjs','protocol.mjs','source-overlay.mjs','chat-tool-envelope.mjs',
  'fresh-assessment-report.mjs','openrouter-metadata.mjs','local-linear-binding.mjs',
  'stopped-author-enrollment.mjs'];
const normalReleaseSHA=normal_delivery ? createHash('sha256').update(canonical(Object.fromEntries(
  normalMembers.map(name=>[name,createHash('sha256').update(readFileSync(join(dirname(fileURLToPath(import.meta.url)),name))).digest('hex')])))).digest('hex') : null;
const authority = new Authority(storage, configuration, {trust, normalDelivery:normal_delivery,
  normalDeliveryReleaseSHA:normalReleaseSHA, stoppedAuthor:bindStoppedAuthorEnrollment(
    dirname(configPath), process.env.UIF_FOO_STOPPED_AUTHOR_ENROLLMENT_SHA256), ...bindLocalLinear(local_effects)});
await authority.realmReady;
if (retirementEnrolled) authority.initializeInstallation();
console.log(JSON.stringify({ready:true}));
const read = createInterface({input:process.stdin});
for await (const line of read) {
  let readOnly = false;
  try {
    const q=JSON.parse(line);
    readOnly = retirementEnrolled && q.read_only === true;
    if (readOnly) db.exec('PRAGMA query_only=ON');
    const bound=configuration.peers[q.peer];
    if (!bound) throw new Refusal('role_not_enrolled',403);
    const peer={...bound,expires_at:Math.floor(Date.now()/1000)+10};
    const body=q.body === null ? {} : json(Buffer.from(q.body,'base64'));
    let normalIssue=null;
    if (q.normal_only) {
      if (!normal_delivery || normal_delivery.schema!=='uif.foo-normal-delivery-standing/1' ||
          normal_delivery.installation_sha256!==authority.realm ||
          normal_delivery.release_sha256!==normalReleaseSHA ||
          !Object.values(configuration.peers).some(p=>p.role==='native' && p.session_id===normal_delivery.native_session) ||
          !Object.values(configuration.peers).some(p=>p.role==='control' && p.session_id===normal_delivery.control_session))
        throw new Refusal('normal_delivery_standing_unbound',403);
      normalIssue=await normalDeliveryScope(authority,q.path,body,peer);
    }
    await reserveNormalDeliveryOriginal(authority,normalIssue,q.path,body,peer);
    const value=await authority.handle(q.path,body,peer,q.permit,{ readOnly });
    if (value instanceof Response) {
      const bytes=Buffer.from(await value.arrayBuffer());
      console.log(JSON.stringify({status:value.status,
        headers:Object.fromEntries(value.headers),body:bytes.toString('base64')}));
    } else {
      console.log(JSON.stringify({status:200, headers:{'content-type':'application/json'},
        body:Buffer.from(JSON.stringify(value)).toString('base64')}));
    }
  } catch (e) {
    const value=JSON.stringify({error:e instanceof Refusal ? e.message : 'local_authority_unavailable'});
    console.log(JSON.stringify({status:e instanceof Refusal ? e.status : 503,
      headers:{'content-type':'application/json'},body:Buffer.from(value).toString('base64')}));
  } finally {
    if (readOnly) db.exec('PRAGMA query_only=OFF');
  }
}
db.close();
