const assert = require('node:assert/strict');
const {randomUUID} = require('node:crypto');
const {test} = require('node:test');
const {bridge} = require('./domain-service/model-bridge.cjs');

function fixture() {
  const profile={baseURL:'http://127.0.0.1:1234/v1',api:'openai-completions'};
  const selection={provider:'fixture',model:'one'};
  const catalog=[{id:'one',baseUrl:'https://first.invalid/model'}];
  const calls=[];
  const ctx={
    get:()=>undefined,
    agentDefaultModel:{currentSelection:()=>selection},
    settings:{describe:options=>{
      assert.equal(options.redactSecrets,true);
      return [{ns:'llm-pi-ai',value:{providers:{fixture:profile}}}];
    }},
    llm:{
      listProviders:()=>[{id:'fixture'}],
      listConfigurableProviders:()=>[{provider:'fixture',settingsNs:'llm-pi-ai',settingsPath:['providers','fixture']}],
      listModels:async()=>[{id:'one'},{id:'two'}],
      prepareCall:async config=>({config,async *stream(options) {
        calls.push(options);
        yield {type:'block-end',block:{type:'text',text:'synthetic reply'}};
        yield {type:'finish',reason:{kind:'stop'}};
      }})
    }
  };
  const service=bridge(ctx,{get:()=>undefined},()=>catalog);
  function request(input) {
    return new Promise(resolve=>{
      const record={child:{stdin:{write:line=>resolve(JSON.parse(line))}}};
      service.event(record,{modelRequest:randomUUID(),...input});
    });
  }
  return {ctx,profile,selection,calls,request,service,catalog};
}
test('authorized selection stays on the pinned route and carries a single tool-free message',async()=>{
  const f=fixture();
  const route=await f.request({op:'status'});
  assert.equal(route.available,true);
  f.selection.model='two';
  const input={provider:route.provider,model:route.model,routeDigest:route.routeDigest,
    op:'generate',system:'Synthetic instruction',prompt:'Synthetic goal',maxTokens:512};
  assert.equal((await f.request(input)).text,'synthetic reply');
  assert.equal(f.calls[0].model,'one');
  assert.equal(f.calls[0].tools,undefined);
  assert.equal(f.calls[0].sessionId,undefined);
  assert.deepEqual(f.calls[0].messages,[{role:'user',content:[{type:'text',text:'Synthetic goal'}]}]);
  f.profile.baseURL='http://127.0.0.1:5678/v1';
  assert.equal((await f.request(input)).error,'changed');
  assert.equal(f.calls.length,1);
  f.selection.provider='cios-local';
  assert.equal((await f.request({op:'status'})).available,false);
});
test('a changed built-in model endpoint invalidates previous consent',async()=>{
  const f=fixture();
  delete f.profile.baseURL;
  const {provider,model,routeDigest}=await f.request({op:'status'});
  f.catalog[0].baseUrl='https://second.invalid/model';
  const result=await f.request({op:'generate',provider,model,routeDigest,system:'instruction',prompt:'goal',maxTokens:8});
  assert.equal(result.error,'changed');
  assert.equal(f.calls.length,0);
});
test('adapter failures return codes without exposing prompt or provider exceptions',async()=>{
  const f=fixture();
  const {provider,model,routeDigest}=await f.request({op:'status'});
  f.ctx.llm.prepareCall=async()=>{throw Error('PRIVATE TEST PROVIDER ERROR');};
  const result=await f.request({op:'generate',provider,model,routeDigest,system:'instruction',prompt:'private',maxTokens:8});
  assert.equal(result.error,'failed');
  assert.deepEqual(Object.keys(result).sort(),['modelReply','ok','error'].sort());
});

test('an offline selection and a pinned task both require the active offline plugin',async()=>{
  const f=fixture();
  f.selection.provider='cios-offline';
  f.selection.model='a'.repeat(64);
  assert.equal((await f.request({op:'status'})).error,'unavailable');
  assert.equal((await f.request({op:'offline-check'})).error,'unavailable');
  f.ctx.get=name=>name==='ciosOfflineModels' ? {} : undefined;
  assert.equal((await f.request({op:'status'})).offlineDigest,f.selection.model);
  f.selection.provider='fixture';
  assert.equal((await f.request({op:'offline-check'})).available,true);
  assert.equal(f.calls.length,0);
});
