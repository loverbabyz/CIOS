// Cordis owns this generation and its children. DSH exposes only the workbench address.
const { spawn, execFile } = require('node:child_process');
const { existsSync, realpathSync } = require('node:fs');
const { promisify } = require('node:util');
const path = require('node:path');
const { createInterface } = require('node:readline');
const {pythonEnv} = require('./python-env.cjs');
exports.name = 'cios-workbench';
exports.inject = ['webServer','llm','sessionController','workspaceRegistry','agentDefaultModel','settings','credentials'];
exports.apply = function apply(ctx) {
  const resources = path.resolve(realpathSync(__dirname),'../../..');
  ctx.inject(['ciosDesktopMenu'],scope=>scope.effect(()=>scope.ciosDesktopMenu.register(exports.name),'workbench menu'));
  const home = process.env.DSH_HOME;
  if (!home || !path.isAbsolute(home)) throw Error('缺少 CIOS 桌面配置目录');
  const chats = require('./chat.cjs').install(ctx,home,resources);
  const upstream = require('node:module').createRequire(path.join(resources,'dsh/app.asar/package.json'));
  const environment = upstream('@deepseek-ai/dsh-launch-environment').launchEnvironmentOf(ctx);
  // The catalog publishes only an ESM import entry. Resolve it against the signed adapter package.
  const piPackage = require('node:module').findPackageJSON('@earendil-works/pi-ai',
    require('node:url').pathToFileURL(upstream.resolve('@deepseek-ai/dsh-llm-pi-ai')));
  const catalogEntry = upstream(piPackage).exports['./providers/*'].import.replace('*','all');
  const {getBuiltinModels} = upstream(path.resolve(path.dirname(piPackage),catalogEntry));
  const models = require('./model-bridge.cjs').bridge(ctx,environment,getBuiltinModels);
  const records = new Map();
  let disposed = false;
  const python = path.join(resources,'python/bin/python3.12');
  // Only an active plugin opens the workspace. Keep failures local to this panel.
  let workspace;
  function prepare() {
    if (!workspace) workspace = promisify(execFile)(python,['-I','-B',path.join(__dirname,'workspace.py'),home,resources],{env:pythonEnv()})
      .then(({stdout}) => JSON.parse(stdout).state)
      .catch(() => { workspace = undefined; throw Error('工作区未就绪，请通过 Dock 图标的 CIOS 菜单核对数据目录与组件。'); });
    return workspace;
  }
  function address(domain,state) {
    if (records.has(domain)) return records.get(domain).ready;
    if (!existsSync(path.join(state, domain === 'enterprise' ? 'enterprise/cios.sqlite3' : 'cios.sqlite3')))
      throw Error('该域尚未初始化。请通过桌面启动器的企业初始化入口选择原版 Digital Key 组件。');
    const child = spawn(python,['-I','-B','-u',path.join(resources,'engine/desktop/host.py'),'serve',domain,state],{
      stdio:['pipe','pipe','pipe'], env:{...pythonEnv(),CIOS_MODEL_DIR:path.join(resources,'inference'),CIOS_MODEL_PYTHON:python,
        CIOS_DSH_MODEL_BRIDGE:'1', ...(ctx.get('ciosOfflineModels') ? {CIOS_MODEL_LIBRARY:ctx.get('ciosOfflineModels').library()} : {})}
    });
    const record = {child,domain};
    records.set(domain,record);
    child.stderr.resume();
    child.stdin.on('error',()=>{});
    record.ready = new Promise((resolve,reject)=>{
      const timer = setTimeout(()=>{ child.kill(); reject(Error('工作台启动超时')); },30000);
      const lines = createInterface({input:child.stdout});
      lines.on('line',line=>{
        let ready;
        try { ready=JSON.parse(line); } catch { return; }
        if (models.event(record,ready)) return;
        if (chats.event(record,ready)) return;
        if (ready.domain !== domain || !Number.isInteger(ready.port) || ready.port<1 || ready.port>65535) return;
        clearTimeout(timer);
        resolve('http://127.0.0.1:'+ready.port+'/workbench/#desk');
      });
      child.once('error',()=>{ clearTimeout(timer);reject(Error('无法启动工作台')); });
      child.once('close',()=>{ models.closed(record);chats.closed(record);clearTimeout(timer);if(records.get(domain)===record)records.delete(domain);
        reject(Error('工作台启动失败，请检查本地域与迁移状态')); });
    });
    return record.ready;
  }
  ctx.effect(()=>()=>{ disposed=true; for(const record of records.values()) { models.closed(record); record.child.stdin.end(); } }, 'CIOS domain lifetime');
  ctx.effect(()=>ctx.webServer.register({kind:'prefix',path:'/cios/domains',resource:async req=>{
    const pathname=new URL(req.url).pathname;
    const chat=pathname.match(/^\/cios\/domains\/chats\/([0-9a-f-]{36})$/);
    if (chat && req.method==='GET') return Response.json({ready:chats.ready(chat[1])},{headers:{'Cache-Control':'no-store'}});
    const name=pathname.split('/').pop();
    if(req.method!=='GET'||!['status','enterprise','family'].includes(name))return new Response(null,{status:404});
    try {
      const state=await prepare();
      if(disposed) return new Response(null,{status:503});
      const result=name==='status' ? {
        enterprise:existsSync(path.join(state,'enterprise/cios.sqlite3')),family:existsSync(path.join(state,'cios.sqlite3'))
      } : {domain:name,url:await address(name,state)};
      return Response.json(result,{headers:{'Cache-Control':'no-store'}});
    }
    catch(err) { return Response.json({error:err.message},{status:503,headers:{'Cache-Control':'no-store'}}); }
  }}),'CIOS local domains');
};
