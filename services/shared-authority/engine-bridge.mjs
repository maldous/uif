import { DatabaseSync } from 'node:sqlite';
import { createInterface } from 'node:readline';
import { Authority } from './authority.mjs';
import { Refusal, json } from './protocol.mjs';
import { readFileSync } from 'node:fs';
import { bindLocalLinear } from './local-linear-binding.mjs';
process.umask(0o077);
const [dbPath, configPath] = process.argv.slice(2);
const {configuration, trust, local_effects} = JSON.parse(readFileSync(configPath,'utf8'));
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
const authority = new Authority(storage, configuration, {trust, ...bindLocalLinear(local_effects)});
await authority.realmReady;
console.log(JSON.stringify({ready:true}));
const read = createInterface({input:process.stdin});
for await (const line of read) {
  try {
    const q=JSON.parse(line);
    const bound=configuration.peers[q.peer];
    if (!bound) throw new Refusal('role_not_enrolled',403);
    const peer={...bound,expires_at:Math.floor(Date.now()/1000)+10};
    const value=await authority.handle(q.path,q.body === null ? {} : json(Buffer.from(q.body,'base64')),peer,q.permit);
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
  }
}
db.close();
