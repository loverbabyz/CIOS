// Signed account plugin entry. Electron obtains a verified principal before it imports DSH.
import {app, BrowserWindow, ipcMain} from 'electron';
import {createHash, randomBytes} from 'node:crypto';
import {execFileSync} from 'node:child_process';
import {createServer} from 'node:net';
import {once} from 'node:events';
import {existsSync, mkdirSync, mkdtempSync, readFileSync, renameSync, rmSync, statSync, writeFileSync, readdirSync} from 'node:fs';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
import pythonEnvironment from '../cios-domain-service/python-env.cjs';

const domains = ['enterprise','family'];
const tokenPattern = /^[a-f0-9]{64}$/;
const random = () => randomBytes(32).toString('hex');
const gateFile = path.join(import.meta.dirname,'gate.html');

export async function enterDesktop({base,resources,ticket,args}) {
  const python = path.join(resources,'python/bin/python3.12');
  const engine = path.join(resources,'engine');
  const run = (file,argv,input) => JSON.parse(execFileSync(python,['-I','-B',file,...argv],{
    encoding:'utf8',input:JSON.stringify(input ?? {}),env:pythonEnvironment.pythonEnv(),timeout:60000,
    stdio:['pipe','pipe','pipe']
  }));
  const {state} = run(path.join(import.meta.dirname,'../cios-domain-service/workspace.py'),[base,resources]);
  process.env.CIOS_WORKBENCH_WORKSPACE = state;
  const authority = (domain,action,data) => {
    if (!domains.includes(domain)) throw Error('未知域');
    return run(path.join(import.meta.dirname,'authority.py'),[engine,state,domain,action],data);
  };
  const pending = path.join(base,'unlocks');
  mkdirSync(pending,{recursive:true,mode:0o700});
  const maxAge = 60000;
  for (const name of readdirSync(pending)) {
    const file = path.join(pending,name);
    if (!tokenPattern.test(name) || Date.now()-statSync(file).mtimeMs<=maxAge) continue;
    rmSync(file,{force:true});
  }
  let identity,domain;
  if (ticket && tokenPattern.test(ticket)) {
    const file = path.join(pending,ticket), claim = file+'.'+process.pid;
    if (existsSync(file)) {
      renameSync(file,claim);
      try {
        const handoff=JSON.parse(readFileSync(claim,'utf8'));
        if (Date.now()-handoff.issued<=maxAge && handoff.state===state) {
          const checked=authority(handoff.domain,'verify',{key:handoff.key});
          if (checked.ok) {identity=checked;domain=handoff.domain;}
        }
      } finally {rmSync(claim,{force:true});}
    }
  }

  if (!identity) {
    async function showGate() {
      await app.whenReady();
      const gate = new BrowserWindow({title:'登录 CIOS',width:440,height:480,resizable:false,
        webPreferences:{sandbox:true,contextIsolation:true,nodeIntegration:false,preload:path.join(import.meta.dirname,'gate-preload.cjs')}});
      const trusted = event => event.sender === gate.webContents && event.senderFrame === gate.webContents.mainFrame &&
        event.senderFrame.url === pathToFileURL(gateFile).href;
      gate.webContents.setWindowOpenHandler(()=>({action:'deny'}));
      gate.webContents.on('will-navigate',e=>e.preventDefault());
      let leaving=false;
      ipcMain.handle('cios:login-domains',event=>trusted(event)?domains.filter(d=>
        existsSync(path.join(state,d==='enterprise'?'enterprise/cios.sqlite3':'cios.sqlite3'))):[]);
      ipcMain.handle('cios:login',(event,data)=>{
        if (!trusted(event) || leaving || !domains.includes(data?.domain) || typeof data.username!=='string' ||
            !data.username.length || data.username.length>150 || typeof data.password!=='string' || data.password.length>4096)
          return {ok:false,error:'请检查域与用户名。'};
        try {
          const member=authority(data.domain,'login',{username:data.username,password:data.password});
          if (!member.ok) return {ok:false,error:'用户名或密码不正确。'};
          const id=random();
          writeFileSync(path.join(pending,id),JSON.stringify({domain:data.domain,key:member.key,state,issued:Date.now()}),
            {flag:'wx',mode:0o600});
          leaving=true;
          app.relaunch({args:[...args,'--cios-ticket='+id]});
          setImmediate(()=>app.quit());
          return {ok:true};
        } catch {return {ok:false,error:'无法验证账号，请检查本域服务。'};}
      });
      gate.on('closed',()=>app.quit());
      await gate.loadFile(gateFile);
    }
    showGate().catch(()=>app.exit(1));
    return null;
  }

  const principal=createHash('sha256').update(JSON.stringify([state,domain,identity.space])).digest('hex');
  const home=path.join(base,'members',principal);
  mkdirSync(home,{recursive:true,mode:0o700});
  const privateData=path.join(home,'native');
  const location=path.join(privateData,'DSH NEXT','home');
  mkdirSync(location,{recursive:true,mode:0o700});
  // DSH normally prefers its last selected directory. Pin it to this verified account on every start.
  writeFileSync(path.join(location,'desktop-next-location.json'),JSON.stringify({home}),{mode:0o600});
  app.setPath('appData',privateData);
  process.env.DSH_HOME=home;
  process.env.DSH_DESKTOP_NEXT_HOME=home;
  process.env.CIOS_MEMBER_DOMAIN=domain;
  process.env.CIOS_DESKTOP_BASE=base;

  let locked=false, revoked=false;
  function revoke() {
    if (!revoked) {authority(domain,'logout',{key:identity.key});revoked=true;}
  }
  function lock() {
    if (locked) return;
    locked=true;
    for (const win of BrowserWindow.getAllWindows()) {win.hide();}
    try {revoke();} finally {app.relaunch({args}); app.quit();}
  }
  const directory=mkdtempSync('/tmp/cios-id-');
  const endpoint=path.join(directory,'host'), secret=random();
  process.env.CIOS_ACCOUNT_SOCKET=endpoint;
  process.env.CIOS_ACCOUNT_NONCE=secret;
  const server=createServer(socket=>{
    let buffer='';
    socket.setEncoding('utf8'); socket.setTimeout(3000,()=>socket.destroy());
    socket.on('error',()=>{});
    socket.on('data',part=>{
      buffer+=part;
      if (buffer.length>256 || locked) return socket.destroy();
      if (!buffer.endsWith('\n')) return;
      const [token,action]=buffer.trimEnd().split(' ');
      if(token!==secret) return socket.destroy();
      if(action==='session') socket.end(JSON.stringify({domain,username:identity.username,key:identity.key})+'\n');
      else if(action==='switch') {socket.end('{"ok":true}\n');setImmediate(lock);}
      else socket.destroy();
    });
  });
  server.listen(endpoint);await once(server,'listening');
  const timer=setInterval(()=>{
    try {if(!authority(domain,'verify',{key:identity.key}).ok)lock();} catch {lock();}
  },30000);
  timer.unref();
  app.on('before-quit',()=>{locked=true;try{revoke();}catch{/* The persisted session also has a server-side expiry. */}});
  app.once('will-quit',()=>{clearInterval(timer);server.close();rmSync(directory,{recursive:true,force:true});});
  return {home,lock};
}
