const assert = require('node:assert/strict');
const {test} = require('node:test');
const workbench = require('./dsh-plugin/host.cjs');

test('DSH discovers only domain JSON and chat readiness; it has no HTML gateway', async () => {
  let resource;
  const cleanup = [];
  workbench.apply({
    inject(){},
    effect(register){ cleanup.push(register()); },
    webServer:{register(entry){ resource = entry.resource; }},
    ciosDomains:{status:async()=>({family:true,enterprise:true}), port:async domain=>domain==='family'?1234:1235,
      chatReady:()=>true}
  });
  const read = (path, method='GET') => resource(new Request('http://localhost/cios/domains'+path,{method}));
  assert.deepEqual(await (await read('/enterprise')).json(),{domain:'enterprise',url:'http://127.0.0.1:1235/api/session'});
  assert.deepEqual(await (await read('/family')).json(),{domain:'family',url:'http://127.0.0.1:1234/api/session'});
  for (const path of ['/','/app/','/unknown','/family?query=1','/plugins/cios-accounts/assets/session.js'])
    assert.equal((await read(path)).status,404);
  assert.equal((await read('/family','POST')).status,404);
  cleanup.forEach(dispose=>dispose?.());
  assert.equal((await read('/family')).status,404);
});
