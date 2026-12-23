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
 function replyLimit(res,record=current()){
   if(record?.until!=null)
     res.setHeader('retry-after',String(Math.max(0,Math.ceil((record.until-Date.now())/1000))));
   res.writeHead(429,{'content-type':'application/json','x-should-retry':'false'})
      .end(JSON.stringify({error:{code:limit,message:limit}}));
 }
 function held(res) {
   const record=current();
   if(record===undefined) return false;
   if(record.until!==null && record.until<=Date.now()){unlinkSync(file);return false;}
   replyLimit(res,record);
   return true;
 }
 async function openStream(reply,stop){
   const iterator=_iterSSEMessages(reply,stop);
   const prelude=new Map();
   const retry=reply.headers.get('retry-after');
   const raw=message=>message.raw.join('\n')+'\n\n';
   const code=event=>(event?.type==='response.failed'||event?.type==='error')
     ? event.response?.error?.code??event.error?.code??event.code : undefined;
   function parse(message){
     try {return JSON.parse(message.data);}
     catch {return null;}
   }
   async function* body(first){
     try {
       yield* prelude.values();
       if(first) yield raw(first);
       for await(const message of iterator){
         if(message.data.includes(limit)) observe(code(parse(message)),retry);
         yield raw(message);
       }
     } finally {await iterator.return();}
   }
   try {
     for(;;){
       const next=await iterator.next();
       if(next.done) return {body:body()};
       const message=next.value,event=parse(message);
       const failure=code(event);
       if(failure===limit){
         observe(failure,retry);
         await iterator.return();
         return {limited:true};
       }
       const type=event?.type;
       const marker=(type==='response.created'||type==='response.in_progress')
         && Array.isArray(event.response?.output)&&event.response.output.length===0
         && event.response.usage===null && !prelude.has(type);
       // Anything beyond the two empty lifecycle events is observable
       // output. Preserve the stream and never convert or replay a late effect.
       if(!marker) return {body:body(message)};
       prelude.set(type,raw(message));
     }
   } catch(e){await iterator.return();throw e;}
 }
 return {observe,held,replyLimit,openStream};
}
