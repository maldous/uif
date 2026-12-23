import assert from 'node:assert/strict'
import {mkdtemp, readFile, rm} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {once} from 'node:events'
import {test} from 'node:test'
import {endpoint} from '../../../tools/delivery/gateway/endpoint.mjs'

const cap='subscription_sharing_usage_limit_exceeded'
const marker=type=>({type,response:{output:[],usage:null}})
const failure={type:'response.failed',response:{error:{code:cap}}}
const output={type:'response.output_item.added',item:{type:'function_call',name:'fixture'}}
const sse=events=>events.map(e=>{
 const type=typeof e==='string'?'test':e.type;
 return 'event: '+type+'\ndata: '+(typeof e==='string'?e:JSON.stringify(e))+'\n\n';
}).join('');
async function fixture(t,events,retry){
 const dir=await mkdtemp(join(tmpdir(),'uif-1633-mock.'));
 const file=join(dir,'sharing-limit.json'), providerCalls=[];
 const models=[{slug:'plan-a'},{slug:'plan-b'}];
 const client={
   listModels:async()=>models,
   streamTools:async(payload,consume)=>{
      providerCalls.push(payload.model);
      return consume(new Response(sse(events),{headers:{'content-type':'text/event-stream',
               ...(retry===undefined?{}:{'retry-after':retry})}}));
   }
 };
 const server=endpoint(client,'fixture-only',file).listen(0,'127.0.0.1');
 await once(server,'listening');
 t.after(async()=>{server.close();await once(server,'close');await rm(dir,{recursive:true,force:true});});
 const url='http://127.0.0.1:'+server.address().port+'/v1/';
 const headers={authorization:'Bearer fixture-only','content-type':'application/json'};
 const run=(model='plan-a')=>fetch(url+'responses',{method:'POST',headers,
                    body:JSON.stringify({model,stream:true,input:[{role:'user',content:'fixture'}]})});
 return {run,models:()=>fetch(url+'models',{headers}),providerCalls,
         receipt:async()=>JSON.parse(await readFile(file,'utf8'))};
}
test('typed pre-output terminal failure becomes hard HTTP 429 and holds aliases',async t=>{
 const f=await fixture(t,[marker('response.created'),marker('response.in_progress'),failure]);
 const r=await f.run();assert.equal(r.status,429);
 assert.equal(r.headers.get('x-should-retry'),'false');
 assert.equal((await r.json()).error.code,cap);
 assert.deepEqual(await f.receipt(),{code:cap,until:null});
 assert.equal((await f.run('plan-b')).status,429);
 assert.equal((await f.models()).status,429);
 assert.deepEqual(f.providerCalls,['plan-a']);
});
test('after observable output preserve original stream and do not replay',async t=>{
 const events=[marker('response.created'),output,failure];
 const f=await fixture(t,events);
 const r=await f.run();assert.equal(r.status,200);
 assert.equal(await r.text(),sse(events));
 assert.deepEqual(await f.receipt(),{code:cap,until:null});
 assert.deepEqual(f.providerCalls,['plan-a']);
});
test('unknown output, including invalid metadata, is not safe to convert',async t=>{
 const events=[{type:'response.created',response:{output:[],usage:{input_tokens:5}}},failure];
 const f=await fixture(t,events);
 const r=await f.run();assert.equal(r.status,200);
 assert.equal(await r.text(),sse(events));
 assert.equal((await f.receipt()).code,cap);
 assert.deepEqual(f.providerCalls,['plan-a']);
});
test('normal success and unrelated stream failure are unchanged',async t=>{
 const events=[marker('response.created'),{type:'error',code:'provider_other_error'}];
 const f=await fixture(t,events);
 const r=await f.run();assert.equal(r.status,200);
 assert.equal(await r.text(),sse(events));
 await assert.rejects(f.receipt(),{code:'ENOENT'});
 assert.deepEqual(f.providerCalls,['plan-a']);
});
test('explicit immediate provider reset still returns true current error',async t=>{
 const f=await fixture(t,[failure],'0');
 const r=await f.run();assert.equal(r.status,429);
 assert.equal(r.headers.get('retry-after'),'0');
 assert.equal((await r.json()).error.code,cap);
 assert.equal((await f.models()).status,200);
 assert.deepEqual(f.providerCalls,['plan-a']);
});
test('successful response preserves frame order and never sets a hold',async t=>{
 const events=[marker('response.created'),marker('response.in_progress'),{type:'response.completed',response:{output:[],usage:null}}];
 const f=await fixture(t,events);
 const r=await f.run();assert.equal(r.status,200);
 assert.equal(await r.text(),sse(events));
 await assert.rejects(f.receipt(),{code:'ENOENT'});
 assert.deepEqual(f.providerCalls,['plan-a']);
});
