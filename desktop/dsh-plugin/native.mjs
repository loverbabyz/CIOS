// Trusted native commands for the bundled workbench. The renderer only sees CIOS HTTP pages.
import { app, dialog, shell } from 'electron';
import { existsSync } from 'node:fs';
import path from 'node:path';
import {workspace} from '../cios-domain-service/native-state.mjs';

export function items({home,base,resources}) {
  const {python,run,state}=workspace({home,resources});
  const act=fn=>()=>Promise.resolve().then(fn).catch(e=>dialog.showErrorBox('CIOS',e.message));
  async function createEnterprise(withDiagnostic) {
    const root=await state();
    if(existsSync(path.join(root,'enterprise/cios.sqlite3')))throw Error('此工作区已有企业域。');
    const args=['-I','-B',path.join(resources,'engine/desktop/host.py'),'init','enterprise',root];
    if(withDiagnostic) {
      const result=await dialog.showOpenDialog({title:'选择 Digital Key 0.5.0 wheel',properties:['openFile'],filters:[{name:'Python wheel',extensions:['whl']}]});
      if(result.canceled)return;
      args.push('--wheel',result.filePaths[0]);
    }
    await run(python,args);
    shell.showItemInFolder(path.join(root,'enterprise/config/reviewer.password'));
  }
  async function switchWorkspace() {
    const result=await dialog.showOpenDialog({title:'选择已有 CIOS 安装或数据目录',properties:['openDirectory','showHiddenFiles']});
    if(result.canceled)return;
    const dir=result.filePaths[0];
    const valid=[dir,path.join(dir,'.local')].find(p=>['cios.sqlite3','enterprise/cios.sqlite3'].some(n=>existsSync(path.join(p,n))));
    if(!valid)throw Error('所选目录没有 CIOS 家庭或企业数据库。');
    app.relaunch({args:['--cios-profile='+base,'--cios-workspace='+valid]});
    app.quit();
  }
  return [
    {label:'连接已有 CIOS 目录…',click:act(switchWorkspace)},
    {label:'创建本机企业域…',click:act(()=>createEnterprise(false))},
    {label:'创建 Digital Key 诊断体验域…',click:act(()=>createEnterprise(true))}
  ];
}
