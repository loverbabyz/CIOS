const {existsSync,readFileSync}=require('node:fs');
const path=require('node:path');

// Resolve the installed workspace's catalog without starting a domain or provisioning an account.
function library(home) {
  const saved=path.join(home,'cios-workspace.json');
  const state=process.env.CIOS_WORKBENCH_WORKSPACE ||
    (existsSync(saved) ? JSON.parse(readFileSync(saved,'utf8')).state : path.join(home,'workspace'));
  if(!path.isAbsolute(state))throw Error('CIOS 工作区路径无效');
  const existing=path.join(state,'offline-models');
  return state===path.join(home,'workspace') && !existsSync(existing) ? path.join(home,'offline-models') : existing;
}
module.exports={library};
