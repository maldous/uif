import {planLimit} from './guard.mjs';
import {fileURLToPath} from 'node:url';
import {createServer} from 'node:http';
import {pipeline} from 'node:stream/promises';
import {planRequest} from './payload.mjs';

// Local capability only. The subscription token stays in the DevKit.
export function endpoint(client, key, file=fileURLToPath(new URL('./sharing-limit.json',import.meta.url))) {
 const limit=planLimit(file);
 if(!key) throw new TypeError('Missing local authentication');
 return createServer(async (req,res)=>{
   const stop=new AbortController();
   res.on('close',()=>{if(!res.writableFinished) stop.abort()});
   try {
     if(req.headers.authorization!=='Bearer '+key) return res.writeHead(401).end();
     const models=req.method==='GET' && req.url==='/v1/models';
     if(!models && !(req.method==='POST' && req.url==='/v1/responses')) return res.writeHead(404).end();
     if(limit.held(res)) return;
     const available=await client.listModels({signal:stop.signal});
     if(models) return res.writeHead(200,{'content-type':'application/json'}).end(JSON.stringify({
       object:'list',data:available.map(m=>({id:m.slug,object:'model'}))}));
     let payload;
     try { payload=planRequest(await new Response(req).json()); }
     catch {return res.writeHead(400).end();}
     if (!available.some(m=>m.slug===payload.model)) return res.writeHead(404).end();
     if(limit.held(res)) return;
     await client.streamTools(payload,async reply=>{
       const type=reply.headers.get('content-type')?.split(';')[0].trim().toLowerCase();
       console.info(JSON.stringify({status:reply.status,model:payload.model,type,requestId:reply.headers.get('x-request-id')}));
       const retry=reply.headers.get('retry-after');
       if(retry) res.setHeader('retry-after',retry);
       if(!reply.ok){
         const code=(await reply.json().catch(()=>null))?.error?.code;
         limit.observe(code,retry);
         if(limit.held(res)) return;
         const safe=/^(subscription_sharing_|chatpass_v2_)[a-z_]+$/.test(code)?code:'upstream_unavailable';
         res.writeHead(reply.status,{'content-type':'application/json'}).end(JSON.stringify({error:{code:safe,message:safe}}));
         return;
       }
       if(!reply.body || (type && type!=='text/event-stream')) throw Error('invalid_stream');
       const stream=await limit.openStream(reply,stop);
       if(stream.limited) return limit.replyLimit(res);
       res.writeHead(200,{'content-type':'text/event-stream'});
       await pipeline(stream.body,res);
     },stop.signal);
   } catch (e) {
     console.error(JSON.stringify({failure:e.name,code:e.code,status:e.status}));
     limit.observe(e.code);
     if(!res.headersSent && limit.held(res)) return;
     if(res.headersSent) res.destroy();
     else res.writeHead(503).end();
   }
 });
}
