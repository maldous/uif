import test from 'node:test';
import assert from 'node:assert/strict';
import { bindLocalLinear, localLinearBound } from '../local-linear-binding.mjs';

const binding = {schema:'uif.foo-local-linear-comment-binding/1',linear_credential:'linear-api-key'};
const secret = 'synthetic-fixture-token';
function options(overrides = {}) {
  return {
    credentialDirectory:'/run/credentials/fixture.service',
    canonical:path=>path,
    metadata:()=>({isFile:()=>true,uid:0,nlink:1,mode:0o100400,size:secret.length}),
    read:()=>Buffer.from(secret),
    send:async()=>Response.json({fixture:true}),
    ...overrides,
  };
}

test('absent binding keeps all physical egress closed', async()=>{
  const port = bindLocalLinear(undefined);
  assert.equal(port.linearAuthorization, undefined);
  await assert.rejects(port.provider(new Request('https://api.linear.app/graphql')), /physical_egress_unbound/);
});

test('local Linear mount requires explicit protected credential custody', ()=>{
  for (const value of [null,{}, {...binding, extra:true}, {...binding,linear_credential:'../token'}]) {
    assert.equal(localLinearBound(value), false);
    assert.throws(()=>bindLocalLinear(value,options()), /binding_unverified/);
  }
  for (const info of [
    {uid:1000}, {mode:0o100644}, {nlink:2}, {size:8193}, {isFile:()=>false},
  ]) {
    const valid = options().metadata();
    assert.throws(()=>bindLocalLinear(binding,options({metadata:()=>({...valid,...info})})), /custody/);
  }
  assert.throws(()=>bindLocalLinear(binding, options({canonical:()=>'/different'})), /binding_unverified/);
});

test('mount permits only the existing fixed-origin authenticated Linear sender', async()=>{
  let sends = 0;
  const port = bindLocalLinear(binding,options({send:async req=>{
    sends++;
    assert.equal(req.headers.get('authorization'),secret);
    return Response.json({fixture:true});
  }}));
  const request = (url='https://api.linear.app/graphql', extras={}) => new Request(url,{
    method:'POST',redirect:'manual',headers:{authorization:secret},body:'{}',...extras,
  });
  await port.provider(request());
  for (const bad of [request('https://other.example/graphql'),
    request('https://api.linear.app/graphql',{redirect:'follow'}),
    request('https://api.linear.app/graphql',{headers:{authorization:'other'}})])
    await assert.rejects(port.provider(bad), /physical_egress_unbound/);
  assert.equal(sends,1);
});
