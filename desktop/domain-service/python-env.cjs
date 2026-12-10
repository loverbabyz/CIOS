const os = require('node:os');

function pythonEnv() {
  const env={PATH:'/usr/bin:/bin', LANG:'en_US.UTF-8', HOME:os.homedir(), TMPDIR:os.tmpdir()};
  for (const name of ['CIOS_WORKBENCH_WORKSPACE','CIOS_WORKBENCH_WHEEL'])
    if (process.env[name]) env[name]=process.env[name];
  return env;
}
module.exports = {pythonEnv};
