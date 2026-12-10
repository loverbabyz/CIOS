const {test} = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const path = require('node:path');
const {openGateway} = require('./dsh-plugin/gateway.cjs');
const {createViews} = require('./dsh-plugin/views.cjs');

test('only registered plugin assets and the domain API are exposed', async t => {
  const upstream = http.createServer((req,res)=>{
    assert.equal(req.headers['x-csrftoken'],'fixture');
    res.writeHead(200,{'Content-Type':'application/json','Set-Cookie':['testA=a; HttpOnly','testB=b; HttpOnly']});
    res.end(JSON.stringify({path:req.url, origin:req.headers.origin, host:req.headers.host}));
  });
  await new Promise(resolve=>upstream.listen(0,'127.0.0.1',resolve));
  t.after(()=>{upstream.close(); upstream.closeAllConnections();});
  const views = createViews();
  const folder = path.join(__dirname,'accounts');
  const stop = views.register(folder,require('./accounts/descriptor.json'));
  const gateway = await openGateway('enterprise',{port:async()=>upstream.address().port},views);
  t.after(()=>gateway.close());
  const {origin,host} = new URL(gateway.url);
  const shell = await fetch(gateway.url);
  assert.match(shell.headers.get('Content-Security-Policy'), /script-src 'self'/);
  assert.match(await shell.text(), /\/shell\/start.js/);
  for (const url of ['/family/','/workbench/','/api/session?domain=other','/plugins/cios-accounts/host.cjs']) {
    assert.equal((await fetch(origin+url)).status,404);
  }
  const body={method:'POST',headers:{origin,'x-csrftoken':'fixture','content-type':'application/json'},body:'{}'};
  const response=await fetch(origin+'/api/login',body);
  assert.deepEqual(await response.json(),{path:'/api/login',origin,host});
  assert.equal(response.headers.getSetCookie().length,2);
  assert.equal((await fetch(origin+'/api/login',{...body,headers:{origin:'http://localhost'}})).status,403);
  assert.equal((await fetch(origin+'/api/login',{method:'POST'})).status,403);
  const script='/plugins/cios-accounts/assets/session.js';
  assert.equal((await fetch(origin+script)).status,200);
  stop();
  assert.equal((await fetch(origin+script)).status,404);
  assert.equal((await fetch(origin+'/api/session')).status,503);
});
