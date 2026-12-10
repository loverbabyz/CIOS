// Enter the complete, pinned DSH Desktop application after composing the CIOS profile.
import { app, Menu, dialog } from 'electron';
import { mkdirSync } from 'node:fs';
import { spawnSync } from 'node:child_process';
import path from 'node:path';
import {homedir, tmpdir} from 'node:os';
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
const init=spawnSync(python,parameters,{encoding:'utf8',env:{PATH:'/usr/bin:/bin',HOME:homedir(),TMPDIR:tmpdir(),LANG:'en_US.UTF-8'}});
if(init.status!==0) {
  dialog.showErrorBox('桌面配置初始化失败',init.stderr?.trim().split('\n').pop() || '无法装入桌面配置');
  app.exit(1);
} else {
  for (const [option,key] of [['--cios-workspace','CIOS_WORKBENCH_WORKSPACE'],['--cios-wheel','CIOS_WORKBENCH_WHEEL']]) {
    if(arg(option)) process.env[key]=path.resolve(arg(option));
    else delete process.env[key];
  }
  const packages=path.join(resources,'default-plugins/node_modules');
  const {install}=await import(pathToFileURL(path.join(packages,'cios-platform-models/menu.mjs')).href);
  const workbench=JSON.parse(init.stdout).workbench
    ? await import(pathToFileURL(path.join(packages,'cios-workbench/native.mjs')).href) : null;
  const addMenu=install(home,resources,workbench?.items({home,resources}) || []);
  const upstreamMenu=Menu.setApplicationMenu.bind(Menu);
  Menu.setApplicationMenu=menu=>{addMenu(menu);upstreamMenu(menu);};
  await import(pathToFileURL(path.join(resources,'dsh/app.asar/lib/main.js')).href);
}
