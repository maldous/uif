import {readFileSync,writeFileSync,renameSync,unlinkSync} from 'node:fs';
import {_iterSSEMessages} from './devkit/node_modules/openai/core/streaming.mjs';
const limit='subscription_sharing_usage_limit_exceeded';

// Only an explicit plan-sharing limit affects the other slugs in this client.
export function planLimit(file) {
 function current() {
   try {return JSON.parse(readFileSync(file,'utf8'));}
   catch(e){if(e.code!=='ENOENT') throw e;}
 }
 function observe(code,retry) {
   if(code!==limit) return;
   const until=retry && (/^\d+$/.test(retry)?Date.now()+Number(retry)*1000:Date.parse(retry));
   // In-flight requests can finish out of order. Keep the latest provider reset.
   const previous=current()?.until;
   if(previous>Date.now() && (!Number.isFinite(until) || previous>=until)) return;
   const next=file+'.next';
   writeFileSync(next,JSON.stringify({code,until:Number.isFinite(until)?until:null}),{mode:0o600});
   renameSync(next,file);
   console.warn(JSON.stringify({code,until,usage:'https://chatgpt.com/settings/usage'}));
 }
 function held(res) {
   const record=current();
   if(record===undefined) return false;
   if(record.until!==null && record.until<=Date.now()){unlinkSync(file);return false;}
   if(record.until!==null)res.setHeader('retry-after',String(Math.ceil((record.until-Date.now())/1000)));
   res.writeHead(429,{'content-type':'application/json','x-should-retry':'false'})
      .end(JSON.stringify({error:{code:limit,message:limit}}));
   return true;
 }
 async function* events(reply,stop){
   for await(const message of _iterSSEMessages(reply,stop)){
     if(message.data.includes(limit)){
       const event=JSON.parse(message.data);
       if(event.type==='response.failed'||event.type==='error')
         observe(event.response?.error?.code??event.error?.code??event.code,reply.headers.get('retry-after'));
     }
     yield message.raw.join('\n')+'\n\n';
   }
 }
 return {observe,held,events};
}
