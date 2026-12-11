// Run the signed application through its normal launcher and follow each Electron relaunch.
const assert=require('node:assert/strict');
const cp=require('node:child_process'),fs=require('node:fs'),net=require('node:net'),os=require('node:os'),path=require('node:path');
const {setTimeout:delay}=require('node:timers/promises');
const {chromium}=require('playwright-core');
const {verifyBaseConversation}=require('./base-conversation-check.cjs');
const bundle=path.resolve(process.argv[2] || 'dist/CIOS-darwin-arm64/CIOS.app');
const executable=path.join(bundle,'Contents/MacOS/CIOS');
const retained = process.argv[3] === '--project-review' && process.argv[4] === '--keep-new-profile';
const home = retained ? path.resolve(process.argv[5]) : fs.mkdtempSync(path.join(os.tmpdir(),'cios-auth-'));
if (retained) fs.mkdirSync(home, {mode:0o700}); // Refuse to seed an existing profile.
const state=path.join(home,'workspace');
const fileTest=process.argv[3]==='--file-diagnosis';
const projectTest=process.argv[3]==='--project-review';
const enterpriseTest=fileTest || projectTest;
let browser,port;
async function until(fn,description,timeout=100000) {
  const end=Date.now()+timeout;let last;
  do {try{const result=await fn();if(result)return result;}catch(err){last=err;}await delay(250);}while(Date.now()<end);
  throw Error(description+(last?' · '+last.message:''));
}
async function availablePort() {
  const server=net.createServer();
  await new Promise(r=>server.listen(0,'127.0.0.1',r));
  const number=server.address().port;await new Promise(r=>server.close(r));return number;
}
function launch() {
  const child=cp.spawn(executable,['--cios-profile='+home,'--remote-debugging-port='+port],{stdio:'ignore',detached:true});
  child.unref();
}
async function attach(scheme) {
  const endpoint='http://127.0.0.1:'+port;
  await until(async()=> (await (await fetch(endpoint+'/json/list')).json()).some(row=>row.type==='page' && row.url.startsWith(scheme)),'启动 '+scheme);
  browser=await chromium.connectOverCDP(endpoint);
  return until(()=>browser.contexts()[0].pages().find(page=>page.url().startsWith(scheme)),'打开桌面窗口');
}
async function login(role,wrong=false,remember=false) {
  const p=await attach('file:');
  assert.equal(await p.getByRole('tree',{name:'会话'}).count(),0);
  await p.getByLabel('登录域').selectOption(enterpriseTest?'enterprise':'family');
  await p.getByLabel('用户名').fill('synthetic-'+role);
  const password=fs.readFileSync(path.join(state,enterpriseTest?'enterprise':'','config',role+'.password'),'utf8').trim();
  const keep=p.getByRole('checkbox',{name:/保持登录/});
  assert.equal(await keep.isChecked(),false);
  if(remember)await keep.check();
  if(wrong) {
    await p.getByLabel('密码').fill('invalid-test-password');
    await p.getByRole('button',{name:'登录并打开桌面'}).click();
    await p.getByText('用户名或密码不正确。').waitFor();
    assert.equal(fs.existsSync(path.join(home,'members')),false);
  }
  await p.getByLabel('密码').fill(password);
  await p.getByRole('button',{name:'登录并打开桌面'}).click().catch(err=>{if(!p.isClosed())throw err;});
  if (!p.isClosed()) {
    const status=await until(async()=>p.isClosed()?'正在打开':
      p.locator('output').textContent({timeout:1500}).then(t=>t&&!t.includes('正在验证')?t:false),
      '等待账号验证');
    assert.match(status,/正在打开/);
  }
  return desktopAs(role);
}
async function desktopAs(role) {
  const page=await attach('dsh-app:');
  await page.locator('[data-cios-surface][data-user="synthetic-'+role+'"]').waitFor({timeout:90000});
  assert.equal(await page.locator('webview,iframe:visible').count(),0);
  return page;
}
async function api(page,route,body) {
  return page.evaluate(async({route,body})=>{
    const r=await fetch('/api/cios-member',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({route,body})});
    return {status:r.status,data:await r.json()};
  },{route,body});
}
async function write(page,mark) {
  const surface=page.locator('[data-cios-surface]');
  await surface.getByRole('button',{name:'家庭手记',exact:true}).click();
  await surface.getByRole('button',{name:'＋ 写笔记',exact:true}).click();
  await surface.getByLabel('笔记内容').fill(mark+'笔记');
  await surface.getByRole('button',{name:'保存私人笔记'}).click();
  await surface.getByText(mark+'笔记',{exact:true}).first().waitFor();
  const folder='/api/spaces/'+(await api(page,'/api/me')).data.space+'/resources';
  const ids=(await api(page,folder)).data.ids;
  assert.equal(ids.length,1);const note=folder+'/'+ids[0];
  await surface.getByRole('button',{name:'协作工作台'}).click();
  await surface.getByRole('button',{name:'打开原生协作对话'}).click();
  const edit=page.locator('[data-composer-input][contenteditable=true]:visible');
  await edit.fill(mark+'。请两位成员核对采购清单。');await edit.press('Enter');
  await page.getByText(mark+'。请两位成员核对采购清单。',{exact:true}).first().waitFor({timeout:45000});
  await page.getByText('已分发至 2 位成员的工作台。',{exact:false}).first().waitFor({timeout:140000});
  const key=await page.locator('[role=treeitem][aria-selected=true][data-row-key^="session:"]').getAttribute('data-row-key');
  assert.match(key,/^session:[a-f0-9-]{36}$/);
  await page.evaluate(m=>localStorage.setItem('cios-test-plugin-state',m),mark);
  return {note,key,mark};
}
async function ordinaryChat(page) {
  await page.getByRole('button',{name:'账号菜单',exact:true}).filter({visible:true}).first().click();
  await page.getByRole('menuitem',{name:/设置/}).first().click();
  await page.getByRole('dialog').getByRole('button',{name:'模型',exact:true}).click();
  const settings=page.getByRole('region',{name:'基座默认模型'});
  await settings.getByLabel('默认提供方').selectOption('cios-offline');
  await settings.getByLabel('默认模型',{exact:true}).selectOption({label:'Qwen2.5-1.5B-Instruct Q4_K_M'});
  await settings.getByRole('button',{name:'保存基座默认模型'}).click();
  await settings.getByText('已保存基座默认模型。').waitFor();
  await page.keyboard.press('Escape');
  await verifyBaseConversation(page);
  return page.locator('[role=treeitem][aria-selected=true][data-row-key^="session:"]').getAttribute('data-row-key');
}
async function switchAccount(page) {
  await page.getByRole('button',{name:'切换账号',exact:true}).filter({visible:true}).first().click().catch(err=>{if(!page.isClosed())throw err;});
  await until(()=>!browser.isConnected(),'旧 Electron 桌面未退出');
}
async function checkOther(page,other) {
  assert.equal(await page.locator('[data-row-key="'+other.key+'"]').count(),0);
  if(other.ordinary)assert.equal(await page.locator('[data-row-key="'+other.ordinary+'"]').count(),0);
  const denied=await api(page,other.note);
  assert.deepEqual(denied,{status:404,data:{error:'not_found'}});
  assert.notEqual(await page.evaluate(()=>localStorage.getItem('cios-test-plugin-state')),other.mark);
}
async function readOwn(page,own,other) {
  await checkOther(page,other);
  assert.equal((await api(page,own.note)).data.text,own.mark+'笔记');
  assert.equal(await page.evaluate(()=>localStorage.getItem('cios-test-plugin-state')),own.mark);
  if(own.ordinary) {
    const ordinary=page.locator('[data-row-key="'+own.ordinary+'"]');
    if(!await ordinary.isVisible()) {
      const workspace=page.getByRole('treeitem',{name:/default-workspace|默认工作区/}).first();
      if(await workspace.isVisible())await workspace.click();
    }
    await ordinary.click();
    await page.getByText('只用阿拉伯数字回答，7 加 5 等于多少？',{exact:true}).first().waitFor();
    await page.locator('p').filter({hasText:/\b12\b/}).last().waitFor();
  }
  const row=page.locator('[data-row-key="'+own.key+'"]');
  if(!await row.isVisible())await page.getByRole('treeitem',{name:'CIOS 家庭协作',exact:true}).click();
  await row.click();
  await page.getByText(own.mark+'。请两位成员核对采购清单。',{exact:true}).first().waitFor();
  assert.equal(await page.getByText(other.mark+'。请两位成员核对采购清单。',{exact:true}).count(),0);
}
async function quit() {
  const session=await browser.newBrowserCDPSession();
  const {processInfo}=await session.send('SystemInfo.getProcessInfo');
  const pid=processInfo.find(p=>p.type==='browser').id;
  const command=cp.execFileSync('ps',['-p',String(pid),'-o','command='],{encoding:'utf8'});
  assert.ok(command.includes(executable) && command.includes('--cios-profile='+home));
  cp.execFileSync('osascript',['-l','JavaScript','-e',"ObjC.import('AppKit'); $.NSRunningApplication.runningApplicationWithProcessIdentifier("+pid+").terminate"]);
  await until(()=>!browser.isConnected(),'测试桌面未退出');
}
(async()=>{
  port=await availablePort();
  try {
    if(projectTest) {
      if (process.argv[4] && !retained) throw Error('无专业包验收不接受 wheel 参数。');
      launch();
      const gate = await attach('file:');
      const create = gate.getByRole('button', {name:'创建本机企业域'});
      await create.waitFor();
      const family = path.join(state,'cios.sqlite3');
      const before = fs.readFileSync(family);
      assert.equal(fs.existsSync(path.join(state,'enterprise')), false);
      await create.click();
      await gate.getByText(/已创建 synthetic-reviewer/).waitFor();
      assert.deepEqual(fs.readFileSync(family), before);
      assert.equal(fs.existsSync(path.join(state,'enterprise/packages')), false);
      return await require('./test_project_review.cjs').verify({launch,login,switchAccount,quit,api});
    }
    if(fileTest) {
      const resources=path.join(bundle,'Contents/Resources');
      cp.execFileSync(path.join(resources,'python/bin/python3.12'),['-I','-B',path.join(resources,'engine/desktop/host.py'),
        'init','enterprise',state,'--wheel',path.resolve(process.argv[4])]);
      return await require('./test_file_desktop.cjs').verify({home,launch,login,desktopAs,attach,switchAccount,quit});
    }
    launch();let page=await login('alice',true);
    const a=await write(page,'合成甲方蓝册');
    a.ordinary=await ordinaryChat(page);assert.notEqual(a.ordinary,a.key);
    await switchAccount(page);page=await login('bob');await checkOther(page,a);
    const b=await write(page,'合成乙方绿册');
    await switchAccount(page);page=await login('alice');await readOwn(page,a,b);
    await quit();launch();page=await login('bob');await readOwn(page,b,a);
    await quit();
    const homes=fs.readdirSync(path.join(home,'members')).map(n=>path.join(home,'members',n));
    assert.equal(homes.length,2);
    for(const member of homes) {
      const docs=path.join(member,'Documents','deepseek-harness','default-workspace');
      assert.ok(fs.statSync(docs).isDirectory(),'默认工作区必须属于该成员');
      const ordinary=fs.readdirSync(path.join(member,'sessions')).filter(folder=>folder.includes('default-workspace'));
      assert.ok(ordinary.length && ordinary.every(folder=>folder.includes(path.basename(member))));
    }
    console.log('双账号真实桌面通过：错误密码拒绝，原生对话派单，两份私人笔记与插件状态双向隔离，重新登录及完整退出重启后各自回读历史。');
  } finally {
    if(browser?.isConnected())await quit().catch(()=>{});
    // Preserve the isolated fixture on failure for diagnosis, without printing credentials.
  }
})().then(()=>{if(!retained)fs.rmSync(home,{recursive:true,force:true});}).catch(e=>{console.error(e.message,'测试目录',home);process.exitCode=1;});
