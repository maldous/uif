import {endpoint} from './endpoint.mjs';
import {appendFileSync} from 'node:fs';
const failure={type:'response.failed',response:{error:{code:'subscription_sharing_usage_limit_exceeded'}}};
const client={listModels:async()=>[{slug:'mock-plan'}],streamTools:async(payload,consume)=>{appendFileSync('/fixture/plan-provider-calls.txt',payload.model+'\n');return consume(new Response('event: response.failed\ndata: '+JSON.stringify(failure)+'\n\n',{headers:{'content-type':'text/event-stream'}}))}};
endpoint(client,'synthetic','/fixture/hold.json').listen(19877,'127.0.0.1');
