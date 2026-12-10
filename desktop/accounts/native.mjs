// Passwords stay in the recovery files created by the domain provisioning service.
import {dialog,shell} from 'electron';
import {existsSync} from 'node:fs';
import path from 'node:path';
import {workspace} from '../cios-domain-service/native-state.mjs';

export function items(context) {
  const {state}=workspace(context);
  const domains=[['enterprise/config','企业'],['config','家庭']];
  return domains.map(([folder,label])=>({
    label:'定位'+label+'域的初始账户凭据目录',
    async click() {
      try {
        const directory=path.join(await state(),folder);
        if(!existsSync(directory))throw Error('此域尚未初始化。');
        shell.showItemInFolder(directory);
      } catch(error){dialog.showErrorBox('CIOS',error.message);}
    }
  }));
}
