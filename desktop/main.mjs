// The identity plugin selects the private DSH home before the upstream desktop starts.
import {app,dialog} from 'electron';
import {mkdirSync} from 'node:fs';
import {execFileSync} from 'node:child_process';
import path from 'node:path';
import {homedir,tmpdir} from 'node:os';
import {pathToFileURL} from 'node:url';
import {serveNativeMenus} from './native-menus.mjs';

const resources=process.resourcesPath;
const arg=name=>process.argv.find(a=>a.startsWith(name+'='))?.slice(name.length+1);
const base=path.resolve(arg('--cios-profile') || path.join(app.getPath('appData'),'CIOS','DSH'));
const gateData=path.join(base,'entry');
mkdirSync(gateData,{recursive:true,mode:0o700});app.setPath('userData',gateData);
if (!app.requestSingleInstanceLock()) {app.quit();} else {
  try {
    const args=['--cios-profile='+base];
    for(const [flag,key] of [['--cios-workspace','CIOS_WORKBENCH_WORKSPACE'],['--cios-wheel','CIOS_WORKBENCH_WHEEL']]) {
      if(arg(flag)){process.env[key]=path.resolve(arg(flag));args.push(flag+'='+process.env[key]);}
      else delete process.env[key];
    }
    // Preserve an explicitly requested local debugging port across Electron relaunches.
    const port=arg('--remote-debugging-port');
    if(port && /^\d{1,5}$/.test(port))args.push('--remote-debugging-port='+port,'--remote-debugging-address=127.0.0.1');
    const plugin=path.join(resources,'default-plugins/node_modules/cios-accounts/entry.mjs');
    const {enterDesktop}=await import(pathToFileURL(plugin).href);
    const desktop=await enterDesktop({base,resources,ticket:arg('--cios-ticket'),args});
    if(desktop) {
      process.env.DSH_TELEMETRY_DISABLED='1';
      execFileSync(path.join(resources,'python/bin/python3.12'),['-I','-B',path.join(resources,'engine/desktop/launch.py'),
        '--resources',resources,'--cios-profile',desktop.home,'--member'],{env:{PATH:'/usr/bin:/bin',HOME:homedir(),TMPDIR:tmpdir(),LANG:'en_US.UTF-8'}});
      await serveNativeMenus({home:desktop.home,base,resources,lock:desktop.lock});
      await import(pathToFileURL(path.join(resources,'dsh/app.asar/lib/main.js')).href);
    }
  } catch {dialog.showErrorBox('无法打开 CIOS','请检查工作区数据目录与桌面安装。');app.exit(1);}
}
