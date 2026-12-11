// Signed account plugin entry. Electron obtains a verified principal before it imports DSH.
import {app, BrowserWindow, ipcMain} from 'electron';
import {createHash, randomBytes} from 'node:crypto';
import {execFileSync} from 'node:child_process';
import {createServer} from 'node:net';
import {once} from 'node:events';
import {existsSync, mkdirSync, mkdtempSync, readFileSync, renameSync, rmSync, writeFileSync} from 'node:fs';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
import pythonEnvironment from '../cios-domain-service/python-env.cjs';

const domains = ['enterprise','family'];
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
  const remembered = path.join(base,'remembered-session');
  function deviceBinding(domain) {
    const info=execFileSync('/usr/sbin/ioreg',['-rd1','-c','IOPlatformExpertDevice'],{encoding:'utf8',timeout:5000});
    const uuid=/"IOPlatformUUID"\s*=\s*"([0-9a-f-]{36})"/i.exec(info)?.[1];
    if (!uuid) throw Error('无法识别此 Mac');
    return createHash('sha256').update(JSON.stringify([uuid,process.getuid(),base,state,domain])).digest('hex');
  }
  function openMember(domain,member,remember) {
    const grant=authority(domain,'handoff',{key:member.key,remember});
    if (!grant.ok) throw Error('会话已失效');
    app.relaunch({args:[...args,'--cios-ticket='+domain+'.'+grant.ticket]});
    setImmediate(()=>app.quit());
  }
  let identity,domain,keepLogin=false;
  const claim=/^(enterprise|family)\.([a-z0-9]{32})$/.exec(ticket || '');
  if (claim) {
    const checked=authority(claim[1],'claim',{ticket:claim[2]});
    if (checked.ok) {identity=checked;domain=claim[1];keepLogin=checked.remember===true;}
  }

  if (!identity) {
    async function showGate() {
      await app.whenReady();
      if (!ticket && existsSync(remembered)) {
        try {
          const saved=JSON.parse(readFileSync(remembered,'utf8'));
          if (domains.includes(saved.domain)) {
            const checked=authority(saved.domain,'resume',{device_token:saved.token,binding:deviceBinding(saved.domain)});
            if (checked.ok) {
              openMember(saved.domain,checked,true);
              return;
            }
          }
        } catch { /* Return to password authentication if the device registration cannot be verified. */ }
        rmSync(remembered,{force:true});
      }
      const gate = new BrowserWindow({title:'登录 CIOS',width:440,height:520,resizable:false,
        webPreferences:{sandbox:true,contextIsolation:true,nodeIntegration:false,preload:path.join(import.meta.dirname,'gate-preload.cjs')}});
      const trusted = event => event.sender === gate.webContents && event.senderFrame === gate.webContents.mainFrame &&
        event.senderFrame.url === pathToFileURL(gateFile).href;
      gate.webContents.setWindowOpenHandler(()=>({action:'deny'}));
      gate.webContents.on('will-navigate',e=>e.preventDefault());
      let leaving=false;
      ipcMain.handle('cios:login-domains',event=>trusted(event)?domains.filter(d=>
        existsSync(path.join(state,d==='enterprise'?'enterprise/cios.sqlite3':'cios.sqlite3'))):[]);
      ipcMain.handle('cios:create-enterprise',event=>{
        if (!trusted(event) || leaving) return {ok:false,error:'无法创建企业域。'};
        try {
          execFileSync(python,['-I','-B',path.join(engine,'desktop/host.py'),'init','enterprise',state],
            {env:pythonEnvironment.pythonEnv(),timeout:60000,stdio:'pipe'});
          return {ok:true,config:path.join(state,'enterprise','config')};
        } catch {
          return {ok:false,error:existsSync(path.join(state,'enterprise')) ?
            '企业目录已存在，请使用已有账号或检查数据目录。' : '创建失败，请检查数据目录和可用空间。'};
        }
      });
      ipcMain.handle('cios:login',(event,data)=>{
        if (!trusted(event) || leaving || !domains.includes(data?.domain) || typeof data.username!=='string' ||
            !data.username.length || data.username.length>150 || typeof data.password!=='string' || data.password.length>4096)
          return {ok:false,error:'请检查域与用户名。'};
        const remember = data.remember===true;
        let member, opened=false;
        leaving=true;
        try {
          member=authority(data.domain,'login',{username:data.username,password:data.password,remember,
            binding:remember?deviceBinding(data.domain):undefined});
          if (!member.ok) return {ok:false,error:'用户名或密码不正确。'};
          if (remember) {
            const record=JSON.stringify({domain:data.domain,token:member.device_token});
            const temp=remembered+'.'+random();
            try {writeFileSync(temp,record,{flag:'wx',mode:0o600});renameSync(temp,remembered);}
            finally {rmSync(temp,{force:true});}
          } else rmSync(remembered,{force:true});
          openMember(data.domain,member,remember);
          opened=true;
          return {ok:true};
        } catch {
          if (member?.ok) authority(data.domain,'logout',{key:member.key});
          return {ok:false,error:remember?'未能保持登录，请检查本域服务和工作区目录。':'无法验证账号，请检查本域服务。'};
        } finally {leaving=opened;}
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
    keepLogin=false;
    try {rmSync(remembered,{force:true});} finally {
      try {revoke();} finally {app.relaunch({args}); app.quit();}
    }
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
  app.on('before-quit',()=>{locked=true;try{if (!keepLogin) revoke();}catch{/* Sessions have a server-side expiry. */}});
  app.once('will-quit',()=>{clearInterval(timer);server.close();rmSync(directory,{recursive:true,force:true});});
  return {home,lock};
}
