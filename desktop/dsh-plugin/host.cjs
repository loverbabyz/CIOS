// Cordis owns this generation and its children. DSH exposes only the workbench address.
const { spawn } = require('node:child_process');
const { existsSync } = require('node:fs');
const path = require('node:path');
const { createInterface } = require('node:readline');
exports.name = 'cios-workbench';
exports.inject = ['webServer'];
exports.apply = function apply(ctx) {
  const { resources, state } = require('./local.json');
  if (![resources,state].every(p => typeof p === 'string' && path.isAbsolute(p))) throw Error('CIOS 目录设置无效');
  const records = new Map();
  const python = path.join(resources,'python/bin/python3.12');
  function address(domain) {
    if (records.has(domain)) return records.get(domain).ready;
    if (!existsSync(path.join(state, domain === 'enterprise' ? 'enterprise/cios.sqlite3' : 'cios.sqlite3')))
      throw Error('该域尚未初始化。请通过桌面启动器的企业初始化入口选择原版 Digital Key 组件。');
    const child = spawn(python,['-I','-B','-u',path.join(resources,'engine/desktop/host.py'),'serve',domain,state],{
      stdio:['pipe','pipe','pipe'], env:{PATH:'/usr/bin:/bin',LANG:'en_US.UTF-8',HOME:require('node:os').homedir(),
        TMPDIR:require('node:os').tmpdir(),CIOS_MODEL_DIR:path.join(resources,'inference'),CIOS_MODEL_PYTHON:python}
    });
    const record = {child};
    records.set(domain,record);
    child.stderr.resume();
    child.stdin.on('error',()=>{});
    record.ready = new Promise((resolve,reject)=>{
      const timer = setTimeout(()=>{ child.kill(); reject(Error('工作台启动超时')); },30000);
      const lines = createInterface({input:child.stdout});
      lines.on('line',line=>{
        let ready;
        try { ready=JSON.parse(line); } catch { return; }
        if (ready.domain !== domain || !Number.isInteger(ready.port) || ready.port<1 || ready.port>65535) return;
        clearTimeout(timer);
        resolve('http://127.0.0.1:'+ready.port+'/workbench/#goals');
      });
      child.once('error',()=>{ clearTimeout(timer);reject(Error('无法启动工作台')); });
      child.once('close',()=>{ clearTimeout(timer);if(records.get(domain)===record)records.delete(domain);
        reject(Error('工作台启动失败，请检查本地域与迁移状态')); });
    });
    return record.ready;
  }
  ctx.effect(()=>()=>{ for(const {child} of records.values()) child.stdin.end(); }, 'CIOS domain lifetime');
  ctx.effect(()=>ctx.webServer.register({kind:'prefix',path:'/cios/domains',resource:async req=>{
    const name=new URL(req.url).pathname.split('/').pop();
    if(req.method==='GET' && name==='status')return Response.json({
      enterprise:existsSync(path.join(state,'enterprise/cios.sqlite3')),family:existsSync(path.join(state,'cios.sqlite3'))
    },{headers:{'Cache-Control':'no-store'}});
    if(req.method!=='GET'||!['enterprise','family'].includes(name))return new Response(null,{status:404});
    try { return Response.json({domain:name,url:await address(name)},{headers:{'Cache-Control':'no-store'}}); }
    catch(err) { return Response.json({error:err.message},{status:503,headers:{'Cache-Control':'no-store'}}); }
  }}),'CIOS local domains');
};
