// The authenticated domain process owns consent. Only its private stdio pipe reaches this bridge.
const {createHash} = require('node:crypto');
const uuid = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i;
const knownDeepSeek = new Set(['deepseek-official','deepseek-account']);
const allowedErrors = new Set(['unavailable','changed','invalid','busy','failed','timeout','cancelled']);
const bounded = (value,limit) => typeof value==='string' && value.length>0 && value.length<=limit;

function routeInfo(ctx,environment,builtinModels,provider,model) {
  if (!bounded(provider,160) || !bounded(model,256) || provider==='cios-local') return;
  if (!ctx.llm.listProviders().some(row=>row.id===provider)) return;
  const route = ctx.llm.listConfigurableProviders().find(row=>row.provider===provider);
  if (!route) return;
  const section = ctx.settings.describe({redactSecrets:true}).find(row=>row.ns===route.settingsNs);
  if (!section) return;
  const profile = route.settingsPath.reduce((value,key)=>value?.[key],section.value) ?? {};
  const envNames = knownDeepSeek.has(provider) ? ['DEEPSEEK_BASE_URL'] : (route.baseURLEnv || []);
  const envValues = envNames.map(name=>[name,environment.get(name)?.value ?? null]);
  // Match the pinned pi-ai adapter's route override → model catalog → provider order.
  const catalogModel = !profile.baseURL && route.settingsPath[0]==='providers'
    ? builtinModels(provider).find(entry=>entry.id===model) : undefined;
  const endpoint = profile.baseURL || catalogModel?.baseUrl || route.defaultBaseURL ||
    (knownDeepSeek.has(provider) ? 'https://api.deepseek.com/anthropic' : null);
  // Routes with neither a known destination nor endpoint configuration cannot be pinned.
  if (!endpoint && !envValues.some(([,value])=>value)) return;
  const identity = [provider,model,route.settingsNs,route.settingsPath,endpoint,profile.api ?? null,
    profile.apiKeyEnv ?? null,envValues];
  return {provider,model,routeDigest:createHash('sha256').update(JSON.stringify(identity)).digest('hex'),
    credentialRef:profile.apiKeyEnv};
}

function bridge(ctx,environment,builtinModels) {
  const active = new Map();
  function send(record,id,value) {
    if (!record.child.stdin.destroyed && !record.child.stdin.writableEnded)
      record.child.stdin.write(JSON.stringify({modelReply:id,...value})+'\n',()=>{});
  }
  async function perform(input,signal) {
    // Pinned collaborations check the plugin itself independently of the current default.
    if(input.op==='offline-check') {
      if(!ctx.get('ciosOfflineModels'))throw Error('unavailable');
      return {ok:true,available:true};
    }
    const status = input.op==='status';
    if (!status && input.op!=='generate') throw Error('invalid');
    const {provider,model} = status ? ctx.agentDefaultModel.currentSelection() : input;
    if(status && provider==='cios-offline') {
      if(!ctx.get('ciosOfflineModels') || !/^[0-9a-f]{64}$/.test(model))throw Error('unavailable');
      return {ok:true,available:false,offlineDigest:model};
    }
    if(status && input.offlineOnly)return {ok:true,available:false};
    const info = routeInfo(ctx,environment,builtinModels,provider,model);
    const absent = {ok:true,available:false};
    if (!info) { if (status) return absent; throw Error('unavailable'); }
    const {routeDigest,credentialRef} = info;
    if (!status && input.routeDigest!==routeDigest) throw Error('changed');
    if (credentialRef && !(await ctx.credentials.describe(credentialRef)).configured) {
      if (status) return absent;
      throw Error('unavailable');
    }
    signal.throwIfAborted();
    // The official account adapter offers an empty directory when signed out.
    if (!(await ctx.llm.listModels(provider)).some(row=>row.id===model)) {
      if (status) return absent;
      throw Error('unavailable');
    }
    signal.throwIfAborted();
    const selection = {provider,model,routeDigest};
    if (status) return {ok:true,available:true,...selection};
    if (!bounded(input.system,32768) || !bounded(input.prompt,65536) ||
        !Number.isInteger(input.maxTokens) || input.maxTokens<1 || input.maxTokens>4096) throw Error('invalid');
    const call = await ctx.llm.prepareCall({provider,model,maxTokens:input.maxTokens,temperature:0},signal);
    // prepareCall captures the adapter generation. Recheck its destination after asynchronous lookup.
    signal.throwIfAborted();
    if (routeInfo(ctx,environment,builtinModels,provider,model)?.routeDigest!==routeDigest) throw Error('changed');
    const options = {...call.config,system:input.system,purpose:'cios-collaboration',signal,
      messages:[{role:'user',content:[{type:'text',text:input.prompt}]}]};
    let text = '';
    for await (const chunk of call.stream(options)) {
      signal.throwIfAborted();
      if (chunk.type==='block-end' && chunk.block?.type==='text') {
        text += chunk.block.text;
        if (text.length>65536) throw Error('failed');
      }
      if (chunk.type==='finish') {
        if (chunk.reason?.kind!=='stop' || !text.trim()) throw Error('failed');
        return {ok:true,...selection,text};
      }
    }
    throw Error('failed');
  }
  function closed(record) {
    for (const job of active.values()) if (job.record===record) job.controller.abort(Error('cancelled'));
  }
  return {closed,event(record,input) {
    if (!input || typeof input!=='object') return false;
    if (input.modelCancel!==undefined) {
      const job=active.get(input.modelCancel);
      if (job?.record===record) job.controller.abort(Error('cancelled'));
      return true;
    }
    if (input.modelRequest===undefined) return false;
    const id=input.modelRequest;
    if (typeof id!=='string' || !uuid.test(id)) return true;
    if (active.has(id) || active.size>=16) { send(record,id,{ok:false,error:'busy'}); return true; }
    const controller=new AbortController();
    const job={record,controller};
    active.set(id,job);
    const timer=setTimeout(()=>controller.abort(Error('timeout')),90000);
    const abort=()=>finish({ok:false,error:controller.signal.reason.message});
    function finish(value) {
      if (active.get(id)!==job) return;
      active.delete(id);
      clearTimeout(timer);
      controller.signal.removeEventListener('abort',abort);
      send(record,id,value);
    }
    controller.signal.addEventListener('abort',abort,{once:true});
    void perform(input,controller.signal).then(finish,err=>finish({ok:false,
      error:allowedErrors.has(err?.message) ? err.message : 'failed'}));
    return true;
  }};
}
module.exports = {bridge};
