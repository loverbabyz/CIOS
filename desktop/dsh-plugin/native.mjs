// Trusted native commands for the bundled workbench. The renderer only sees CIOS HTTP pages.
import { app, BrowserWindow, MenuItem, dialog, shell } from 'electron';
import { existsSync } from 'node:fs';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import path from 'node:path';
import pythonEnvironment from './python-env.cjs';

export function install({home,resources,arg}) {
  for (const [option,key] of [['--cios-workspace','CIOS_WORKBENCH_WORKSPACE'],['--cios-wheel','CIOS_WORKBENCH_WHEEL']]) {
    const value=arg(option);
    if(value)process.env[key]=path.resolve(value);
    else delete process.env[key];
  }
  const python=path.join(resources,'python/bin/python3.12');
  const run=(bin,args)=>promisify(execFile)(bin,args,{env:pythonEnvironment.pythonEnv()});
  const state=async()=>{
    const {stdout}=await run(python,['-I','-B',path.join(import.meta.dirname,'workspace.py'),home,resources]);
    return JSON.parse(stdout).state;
  };
  const act=fn=>()=>Promise.resolve().then(fn).catch(e=>dialog.showErrorBox('CIOS',e.message));
  async function reveal(domain,role) {
    const file=path.join(await state(),domain==='enterprise'?'enterprise/config':'config',role+'.password');
    if(!existsSync(file))throw Error('此账号沿用开户时设置的密码。');
    shell.showItemInFolder(file);
  }
  async function importEnterprise() {
    const root=await state();
    if(existsSync(path.join(root,'enterprise/cios.sqlite3')))throw Error('此工作区已有企业域。');
    const result=await dialog.showOpenDialog({title:'选择 Digital Key 0.5.0 wheel',properties:['openFile'],filters:[{name:'Python wheel',extensions:['whl']}]});
    if(result.canceled)return;
    await run(python,['-I','-B',path.join(resources,'engine/desktop/host.py'),'init','enterprise',root,'--wheel',result.filePaths[0]]);
    await reveal('enterprise','reviewer');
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
  async function importModel() {
    const result=await dialog.showOpenDialog({title:'导入到当前 CIOS 工作区的离线模型库',
      message:'家庭和企业成员均可选择此模型。导入后将使用合成问题在本机试运行。',
      properties:['openFile'],filters:[{name:'GGUF 对话模型',extensions:['gguf']}]});
    if(result.canceled)return;
    const root=await state();
    const win=BrowserWindow.getFocusedWindow();
    win?.setProgressBar(2);
    let model;
    try {
      const {stdout}=await run(python,['-I','-B',path.join(resources,'engine/cios/offline_models.py'),root,result.filePaths[0],
        '--bundled-dir',path.join(resources,'inference')]);
      model=JSON.parse(stdout);
    } catch(error) {
      throw Error(error.stderr?.trim().split('\n').pop() || '导入失败，请检查可用磁盘空间和 GGUF 文件。');
    } finally {
      if(win && !win.isDestroyed())win.setProgressBar(-1);
    }
    await dialog.showMessageBox({type:'info',message:'离线模型已就绪',detail:model.name+'\n在「CIOS → 模型配置…」中选择。'});
  }
  async function openModels() {
    const win=BrowserWindow.getAllWindows().find(w=>w.webContents.getURL().startsWith('dsh-app://app/'));
    if(!win)throw Error('请先打开 CIOS 工作台窗口。');
    if(win.isMinimized())win.restore();
    win.show();
    win.focus();
    // A fixed navigation request to the DSH shell. The guest retains its seat and session.
    const unhandled=await win.webContents.executeJavaScript(
      "window.dispatchEvent(new Event('cios-open-model-settings',{cancelable:true}))");
    if(unhandled)throw Error('CIOS 工作台尚未就绪，请在加载完成后打开模型配置。');
  }
  function addMenu(menu) {
    if(!menu || menu.getMenuItemById('cios-tools'))return;
    menu.append(new MenuItem({id:'cios-tools',label:'CIOS',submenu:[
      {id:'cios-model-settings',label:'模型配置…',click:act(openModels)},
      {label:'导入离线模型…',click:act(importModel)}, {type:'separator'},
      {label:'连接已有 CIOS 目录…',click:act(switchWorkspace)},
      {label:'初始化企业域…',click:act(importEnterprise)}, {type:'separator'},
      ...[['enterprise','reviewer','复核人'],['enterprise','analyst','分析员'],['family','alice','成员一'],['family','bob','成员二']].map(
        ([domain,role,label])=>({label:'定位'+label+'的密码文件',click:act(()=>reveal(domain,role))}))
    ]}));
  }
  return addMenu;
}
