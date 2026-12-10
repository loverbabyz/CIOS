import {BrowserWindow,MenuItem,dialog} from 'electron';
import {execFile} from 'node:child_process';
import {promisify} from 'node:util';
import path from 'node:path';
import catalog from './library.cjs';

export function install(home,resources,workbench) {
  function shell() {
    const win=BrowserWindow.getAllWindows().find(w=>w.webContents.getURL().startsWith('dsh-app://app/') && !w.webContents.getURL().includes('#recovery'));
    if(!win)throw Error('请先打开 CIOS 主窗口。');
    return win;
  }
  async function openSettings() {
    const win=shell();
    if(win.isMinimized())win.restore();
    win.show();win.focus();
    if(await win.webContents.executeJavaScript("window.dispatchEvent(new Event('cios-platform-settings',{cancelable:true}))"))
      throw Error('基座设置正在加载，请稍后重试。');
  }
  async function importModel() {
    const win=shell();
    const choice=await dialog.showOpenDialog({title:'导入 CIOS 离线模型',properties:['openFile'],filters:[{name:'GGUF',extensions:['gguf']}]});
    if(choice.canceled)return;
    win.setProgressBar(2);
    try {
      const {stdout}=await promisify(execFile)(path.join(resources,'python/bin/python3.12'),['-I','-B',
        path.join(resources,'engine/cios/offline_models.py'),path.dirname(catalog.library(home)),choice.filePaths[0],
        '--bundled-dir',path.join(resources,'inference')],{env:{PATH:'/usr/bin:/bin',LANG:'en_US.UTF-8'}});
      await dialog.showMessageBox({type:'info',message:'离线模型已就绪',detail:JSON.parse(stdout).name+'\n在基座「设置 → 模型」选择。'});
      if(!win.isDestroyed())await win.webContents.executeJavaScript("window.dispatchEvent(new Event('cios-platform-catalog-changed'))");
    } catch(error) {throw Error(error.stderr?.trim().split('\n').pop() || error.message);}
    finally {if(!win.isDestroyed())win.setProgressBar(-1);}
  }
  const action=fn=>()=>fn().catch(err=>dialog.showErrorBox('CIOS',err.message));
  return menu=>{
    if(!menu || menu.getMenuItemById('cios-tools'))return;
    menu.append(new MenuItem({id:'cios-tools',label:'CIOS',submenu:[
      {id:'cios-model-settings',label:'模型配置…',click:action(openSettings)},
      {label:'导入离线模型…',click:action(importModel)},
      ...(workbench.length?[{type:'separator'},...workbench]:[])
    ]}));
  };
}
