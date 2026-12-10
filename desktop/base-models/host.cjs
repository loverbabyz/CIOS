const path=require('node:path');
const {realpathSync}=require('node:fs');
const {execFile}=require('node:child_process');
const {createRequire}=require('node:module');
const {library}=require('./library.cjs');
const provider='cios-offline';
exports.name='cios-platform-models';
exports.inject=['llm'];
exports.apply=function(ctx) {
  const resources=path.resolve(realpathSync(__dirname),'../../..');
  ctx.provide('ciosOfflineModels',{library:()=>library(process.env.DSH_HOME)});
  ctx.inject(['ciosDesktopMenu'],scope=>scope.effect(()=>scope.ciosDesktopMenu.register(exports.name),'model menu'));
  const upstream=createRequire(path.join(resources,'dsh/app.asar/package.json'));
  const {LlmAdapter}=upstream('@deepseek-ai/dsh-llm');
  const python=path.join(resources,'python/bin/python3.12');
  function run(model,messages,signal) {
    const args=['-I','-B',path.join(__dirname,'offline.py'),resources,library(process.env.DSH_HOME)];
    if(model)args.push(model);
    const command=model?'/usr/bin/sandbox-exec':python;
    return new Promise((resolve,reject)=>{
      const child=execFile(command,model?['-p','(version 1)(allow default)(deny network*)',python,...args]:args,
        {env:{PATH:'/usr/bin:/bin',LANG:'en_US.UTF-8'},timeout:model?120000:5000,signal},
        (err,output)=>{
          if(err)return reject(Error('本机模型未能完成请求，请检查模型文件或缩短对话。'));
          try{resolve(JSON.parse(output));}catch{reject(Error('本机模型返回无效。'));}
        });
      child.stdin.on('error',()=>{});
      child.stdin.end(messages && JSON.stringify(messages));
    });
  }
  class Offline extends LlmAdapter {
    providerInfo(){return {id:provider,name:'CIOS 离线'};}
    async listModels(){return (await run()).map(m=>({provider,id:m.digest,name:m.name}));}
    async *stream(options) {
      if(!/^[0-9a-f]{64}$/.test(options.model))throw Error('无效离线模型');
      const messages=[];
      if(options.system)messages.push({role:'system',content:options.system});
      for(const m of options.messages) {
        if(!['user','assistant','system','developer'].includes(m.role))continue;
        const content=m.content.filter(b=>b.type==='text').map(b=>b.text).join('\n');
        if(content)messages.push({role:m.role==='developer'?'system':m.role,content});
      }
      if(!messages.length || Buffer.byteLength(JSON.stringify(messages))>131072)throw Error('对话过长或缺少文字。');
      const text=await run(options.model,messages,options.signal);
      if(typeof text!=='string' || !text.trim())throw Error('本机模型未返回文字。');
      yield {type:'block-start',index:0,blockType:'text'};
      yield {type:'text-delta',index:0,text};
      yield {type:'block-end',index:0,block:{type:'text',text}};
      yield {type:'finish',reason:{kind:'stop'}};
    }
  }
  ctx.llm.registerAdapter([provider],new Offline());
};
