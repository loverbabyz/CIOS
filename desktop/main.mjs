// Enter the complete, pinned DSH Desktop application after composing the CIOS profile.
import { app, Menu, MenuItem, dialog, shell } from 'electron';
import { existsSync, mkdirSync, readFileSync } from 'node:fs';
import { spawnSync, execFile } from 'node:child_process';
import { promisify } from 'node:util';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const resources = process.resourcesPath;
const arg = name => process.argv.find(a=>a.startsWith(name+'='))?.slice(name.length+1);
const home = path.resolve(arg('--cios-profile') || path.join(app.getPath('appData'),'CIOS','DSH'));
const privateAppData = path.join(home,'native');
mkdirSync(privateAppData,{recursive:true,mode:0o700});
app.setPath('appData',privateAppData);
process.env.DSH_DESKTOP_NEXT_HOME=home;
process.env.DSH_HOME=home;
process.env.DSH_TELEMETRY_DISABLED='1';
const python=path.join(resources,'python/bin/python3.12');
const setup=path.join(resources,'engine/desktop/launch.py');
const parameters=['-I','-B',setup,'--resources',resources,'--cios-profile',home];
const selected=arg('--cios-workspace'), wheel=arg('--cios-wheel');
if(selected)parameters.push('--cios-workspace',selected);
if(wheel)parameters.push('--cios-wheel',wheel);
const init=spawnSync(python,parameters,{encoding:'utf8'});
if(init.status!==0) {
  dialog.showErrorBox('CIOS 初始化失败',init.stderr?.trim().split('\n').pop() || '无法初始化工作空间');
  app.exit(1);
} else {
  const state=JSON.parse(readFileSync(path.join(home,'cios-workspace.json'),'utf8')).state;
  const act=fn=>()=>Promise.resolve().then(fn).catch(e=>dialog.showErrorBox('CIOS',e.message));
  function reveal(domain,role) {
    const file=path.join(state,domain==='enterprise'?'enterprise/config':'config',role+'.password');
    if(!existsSync(file))throw Error('此账号沿用开户时设置的密码。');
    shell.showItemInFolder(file);
  }
  async function importEnterprise() {
    if(existsSync(path.join(state,'enterprise/cios.sqlite3')))throw Error('此工作区已有企业域。');
    const result=await dialog.showOpenDialog({title:'选择 Digital Key 0.5.0 wheel',properties:['openFile'],filters:[{name:'Python wheel',extensions:['whl']}]});
    if(result.canceled)return;
    await promisify(execFile)(python,['-I','-B',path.join(resources,'engine/desktop/host.py'),'init','enterprise',state,'--wheel',result.filePaths[0]]);
    reveal('enterprise','reviewer');
  }
  async function switchWorkspace() {
    const result=await dialog.showOpenDialog({title:'选择已有 CIOS 安装或数据目录',properties:['openDirectory','showHiddenFiles']});
    if(result.canceled)return;
    const dir=result.filePaths[0];
    const valid=[dir,path.join(dir,'.local')].find(p=>['cios.sqlite3','enterprise/cios.sqlite3'].some(n=>existsSync(path.join(p,n))));
    if(!valid)throw Error('所选目录没有 CIOS 家庭或企业数据库。');
    app.relaunch({args:['--cios-profile='+home,'--cios-workspace='+valid]});
    app.quit();
  }
  function addMenu(menu) {
    if(!menu || menu.getMenuItemById('cios-tools'))return;
    menu.append(new MenuItem({id:'cios-tools',label:'CIOS',submenu:[
      {label:'连接已有 CIOS 目录…',click:act(switchWorkspace)},
      {label:'初始化企业域…',click:act(importEnterprise)}, {type:'separator'},
      ...[['enterprise','reviewer','复核人'],['enterprise','analyst','分析员'],['family','alice','成员一'],['family','bob','成员二']].map(
        ([domain,role,label])=>({label:'定位'+label+'的密码文件',click:act(()=>reveal(domain,role))}))
    ]}));
  }
  // DSH replaces its application menu after Host startup and locale changes.
  // Compose the CIOS entries with each new menu before it reaches the native menu bar.
  const installMenu=Menu.setApplicationMenu.bind(Menu);
  Menu.setApplicationMenu=menu=>{addMenu(menu);installMenu(menu);};
  await import(pathToFileURL(path.join(resources,'dsh/app.asar/lib/main.js')).href);
}
