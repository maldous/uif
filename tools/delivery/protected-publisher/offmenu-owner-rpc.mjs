// Owner-runtime worker with typed parent-mediated transport. The actual
// authenticated owner/receiver stays in the parent; no credential environment
// or generic command channel is passed to this process.
import {createInterface} from 'node:readline';
import {runIncumbentOffmenuOwner,runIncumbentOffmenuProfile} from './offmenu-owner-runtime.mjs';
const lines=createInterface({input:process.stdin,crlfDelay:Infinity})[Symbol.asyncIterator]();
const MAX=1024*1024;
async function read(){
  const next=await lines.next();
  if(next.done||Buffer.byteLength(next.value)>MAX)throw Error('owner RPC held');
  return JSON.parse(next.value);
}
const send=value=>{
  const bytes=JSON.stringify(value);
  if(Buffer.byteLength(bytes)>MAX)throw Error('owner RPC held');
  process.stdout.write(bytes+'\n');
};
let serial=0;
async function rpc(action,args){
  const id=++serial;send({id,action,args});
  const reply=await read();
  if(reply.id!==id||typeof reply.ok!=='boolean')throw Error('owner RPC held');
  if(!reply.ok){const error=Error('owner effect unconfirmed');error.knownRefused=reply.knownRefused===true;throw error}
  return reply.value;
}
try{
  const initial=await read();
  const {profileTransport,...ordinary}=initial;
  const args={...ordinary,
    observe:()=>rpc('observe',[]),
    github:{getPullRequest:(repository,pr)=>rpc('getPullRequest',[repository,pr]),
      mergePullRequest:request=>rpc('mergePullRequest',[request])},
    linear:{completeIssue:(issue,meta)=>rpc('completeIssue',[issue,meta])}};
  const result=profileTransport===undefined?await runIncumbentOffmenuOwner(args):
    await runIncumbentOffmenuProfile(args,profileTransport);
  send({result});
}catch{
  send({held:true});
  process.exitCode=1;
}
