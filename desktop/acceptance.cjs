// Exercises real Cordis, DSH main-panel slots, native member views and isolated API sessions, CIOS logins and a signed report.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {setTimeout: delay} = require('node:timers/promises');
const {_electron,request} = require('playwright-core');

const bundle = path.resolve(process.argv[2] || 'dist/CIOS-darwin-arm64/CIOS.app');
const wheel = process.argv[3];
async function until(operation, message, timeout=35000) {
  const deadline=Date.now()+timeout;
  let last;
  while(Date.now()<deadline) {
    try {const value=await operation(); if(value)return value;} catch(err){last=err;}
    await delay(200);
  }
  throw Error(message+(last?' ('+last.message+')':''));
}
// All visible actions use the real DSH main frame. Only explicit API probes use the isolated partition.
function memberUI(app,page,domain,username) {
  const panel=page.locator('[role=tabpanel][data-account-domain="'+domain+'"]');
  const surface=panel.locator('[data-cios-surface]');
  const transport=panel.locator('webview[data-cios-session-transport]');
  async function transportInfo() {
    return transport.evaluate(el=>({id:el.getWebContentsId(),url:el.getURL(),partition:el.getAttribute('partition')}));
  }
  async function run(fn,input) {
    const root=await surface.evaluateHandle(el=>el.shadowRoot);
    try {return await root.evaluate(fn,input);} finally {await root.dispose();}
  }
  async function text() {
    return (await panel.innerText())+'\n'+(await surface.count()?await run(root=>[...root.children]
      .filter(el=>!['STYLE','LINK','TEMPLATE'].includes(el.tagName)).map(el=>el.innerText).join('\n')):'');
  }
  async function probe(path) {
    const {url,partition}=await transportInfo();
    assert.match(path,/^\/api\/[a-zA-Z0-9_/-]+$/);
    return app.evaluate(async({session},{url,partition})=>{
      const response=await session.fromPartition(partition).fetch(url,{credentials:'include',cache:'no-store'});
      return {status:response.status,body:await response.json()};
    },{url:new URL(path,url).href,partition});
  }
  return {app,page,panel,surface,run,text,probe,transportInfo,domain,username,
    wait:async fragment=>{
      try {await until(async()=>(await text()).includes(fragment),'当前账户未显示 '+fragment,140000);}
      catch(error) {
        const state=await run(root=>[root.host.dataset.route,root.querySelector('#title')?.textContent,
          root.querySelector('#notice')?.textContent,root.querySelector('#dialog-notice')?.textContent].filter(Boolean).join(' · ')).catch(()=>null);
        throw Error(error.message+(state?' · '+state:''));
      }
    },
    click:async label=>{
      const control=panel.getByRole('button',{name:label,exact:true}).or(panel.getByRole('link',{name:label,exact:true}));
      const summary=panel.locator('summary').filter({hasText:label});
      await control.or(summary).filter({visible:true}).first().click();
    }
  };
}

async function assertNativePanel(page,member) {
  assert.equal(new URL(page.url()).protocol,'dsh-app:');
  assert.equal(await page.locator('iframe:visible, webview:visible').count(),0);
  const hidden=member.panel.locator('webview[data-cios-session-transport]');
  assert.equal(await hidden.getAttribute('aria-hidden'),'true');
  assert.equal(await hidden.getAttribute('tabindex'),'-1');
  const transport=await member.transportInfo();
  const url=new URL(transport.url);
  assert.equal(url.protocol,'http:');
  assert.equal(url.hostname,'127.0.0.1');
  assert.equal(url.pathname,'/api/session');
  assert.ok(url.port && transport.partition);
  assert.equal(await member.panel.locator('webview').count(),1);
  const content=await member.panel.evaluate(el=>{
    const surface=el.querySelector('[data-cios-surface]');
    const view=surface?.shadowRoot?.querySelector('#content');
    const login=el.querySelector('#login');
    return Boolean((view || login)?.ownerDocument===document && window===window.top);
  });
  assert.equal(content,true,'登录或业务界面必须由 DSH 主渲染窗口承载');
}
async function desktopWindow(app) {
  await app.firstWindow();
  await until(()=>app.windows().find(page=>page.url().startsWith('dsh-app://app/')),'DSH 主窗口未启动',90000);
  return app.windows().find(p=>p.url().startsWith('dsh-app://app/'));
}
async function panel(app) {
  const page=await desktopWindow(app);
  await page.getByRole('navigation',{name:'账户管理'}).waitFor({timeout:120000});
  assert.equal(await page.evaluate(()=>typeof window.dshDesktop?.browser?.acquire),'function');
  await until(()=>app.evaluate(({app})=>Boolean(app.dock.getMenu()?.getMenuItemById('cios-tools'))),'CIOS Dock 菜单未注册');
  return page;
}
const fixtureStates=new WeakMap();
function bindFixtureState(app,state) {fixtureStates.set(app,state);}

async function account(app,page,domain,username,{authenticate=true}={}) {
  const nav=page.getByRole('navigation',{name:'账户管理'});
  await nav.waitFor();
  await until(()=>nav.getByRole('button',{name:'添加账户',exact:true}).isEnabled(),'账户切换尚未完成');
  const label=(domain==='family'?'家庭':'企业')+' · '+username;
  const existing=nav.getByRole('tab',{name:label,exact:true});
  if(await existing.count()) {
    await existing.click();
    await until(async()=>await existing.getAttribute('aria-selected')==='true','未选中已保存的账户 '+label);
  }
  else {
    await nav.getByLabel('登录域').selectOption(domain);
    await nav.getByRole('button',{name:'添加账户',exact:true}).click();
  }
  return readActiveAccount(app,page,domain,username,authenticate);
}

async function readActiveAccount(app,page,domain,username,authenticate) {
  const label=(domain==='family'?'家庭':'企业')+' · '+username;
  const member=memberUI(app,page,domain,username);
  const state=await until(async()=>{
    if(await member.panel.locator('#login button[type=submit]:enabled').isVisible())return 'login';
    if(await member.surface.isVisible() && await member.panel.getAttribute('data-account-username')===username)return username;
    return false;
  },'账户界面未就绪 '+label);
  await assertNativePanel(page,member);
  if(state==='login' && authenticate) {
    const role=username.replace(/^synthetic-/,'');
    assert.ok(fixtureStates.has(app),'缺少隔离验收配置');
    await login(member,fixtureStates.get(app),role);
    await page.getByRole('tab',{name:label,exact:true}).waitFor();
  } else if(state!=='login')assert.equal(state,username);
  return member;
}
async function plugins(page,home,restarted=false) {
  await page.locator('.ducs-rail').waitFor();
  await page.getByRole('button',{name:'远程控制',exact:true}).click();
  const dialog=page.locator('dialog[open]').filter({has:page.getByRole('heading',{name:'远程控制'})});
  await dialog.getByRole('button',{name:'开启远程连接'}).waitFor();
  const lan=dialog.getByRole('radio',{name:/同一 Wi.?Fi/i});
  if(!restarted) await lan.click();
  await until(async()=>await lan.getAttribute('aria-checked')==='true','远程控制 Host 未保存局域网选项');
  assert.equal(await dialog.getByRole('checkbox',{name:/随 DSH 启动/}).isChecked(),false);
  assert.ok(fs.existsSync(path.join(home,'dsh-remote-control','cios','preferences.json')));
  if(!restarted && process.argv.includes('--check-lan')) {
    await dialog.getByRole('button',{name:'开启远程连接'}).click();
    const qr=dialog.getByRole('img',{name:'远程控制配对二维码'});
    await qr.waitFor({timeout:25000});
    assert.ok(await qr.evaluate(image=>image.complete && image.naturalWidth>0));
    await dialog.getByRole('button',{name:'关闭远程连接'}).click();
    await dialog.getByRole('button',{name:'开启远程连接'}).waitFor();
    await qr.waitFor({state:'hidden'});
    console.log('隔离配置的局域网连接已开启，配对二维码已显示，连接已关闭。');
  }
  await dialog.getByRole('button',{name:'关闭远程控制面板'}).click();
  await page.getByRole('navigation',{name:'账户管理'}).waitFor();
}
async function openModelSettings(app) {
  await until(()=>app.evaluate(({app})=>Boolean(app.dock.getMenu()?.getMenuItemById('cios-model-settings'))),'模型插件未注册 Dock 菜单');
  const page=await desktopWindow(app);
  const region=page.getByRole('region',{name:'基座默认模型'});
  await until(async()=>{
    if(await region.isVisible())return true;
    await app.evaluate(async ({app,dialog})=>{
      const item=app.dock.getMenu().getMenuItemById('cios-model-settings');
      if(!item?.enabled)throw Error('CIOS 菜单缺少模型配置');
      const previous=dialog.showErrorBox;
      try {dialog.showErrorBox=(_title,message)=>{throw Error(message);};await item.click(item);}
      finally {dialog.showErrorBox=previous;}
    });
    // The DSH renderer can still be attaching its settings store after recovery restarts the host.
    await region.waitFor({timeout:1800});
    return true;
  },'Dock 模型配置菜单未打开基座默认模型',35000);
}

async function checkWorkbenchAppearance(app,page,reviewer) {
  await account(app,page,'family','synthetic-bob');
  const tabs=page.getByRole('tablist',{name:'切换账户'});
  assert.ok(await tabs.getByRole('tab').count()>=2);
  const first=tabs.getByRole('tab').first();
  await account(app,page,'enterprise','synthetic-reviewer');
  assert.equal(await first.getAttribute('aria-selected'),'true');
  await first.focus();
  await first.press('End');
  const last=tabs.getByRole('tab').last();
  await until(()=>last.evaluate(el=>el.matches(':focus') && el.getAttribute('aria-selected')==='true'),
    '键盘未能切换到最后一个已添加账户');
  const locked=await account(app,page,'family','synthetic-bob',{authenticate:false});
  await locked.wait('登录你的空间');
  assert.equal((await privateProbe(locked,'/api/me')).status,401);
  await last.press('Home');
  await until(()=>first.evaluate(el=>el.matches(':focus') && el.getAttribute('aria-selected')==='true'),
    '键盘未能返回第一个已添加账户');
  await account(app,page,'enterprise','synthetic-reviewer');
  await reviewer.click('工作台首页');
  await reviewer.wait('发起 Agent 诊断');
  await page.emulateMedia({colorScheme:'light'});
  for(const [mode,label] of [['dark','深色'],['light','浅色']]) {
    await openModelSettings(app);
    const dialog=page.getByRole('dialog');
    await dialog.getByRole('button',{name:'通用设置',exact:true}).click();
    await dialog.getByRole('button',{name:label,exact:true}).click();
    await until(()=>page.evaluate(dark=>document.body.hasAttribute('data-ds-dark-theme')===dark,mode==='dark'),
      'DSH 未切换外观');
    await dialog.getByRole('button',{name:'模型',exact:true}).click();
    const settings=dialog.getByRole('region',{name:'基座默认模型'});
    const expected=await settings.evaluate(card=>{
      const field=getComputedStyle(card.querySelector('select'));
      const button=getComputedStyle(card.querySelector('button:last-child'));
      return [getComputedStyle(card).backgroundColor,field.height,field.borderRadius,field.color,
        field.backgroundColor,button.backgroundColor,button.color];
    });
    await page.keyboard.press('Escape');
    const actual=()=>reviewer.run(root=>{
      const card=root.querySelector('.desk-composer'), field=getComputedStyle(card.querySelector('input'));
      const button=getComputedStyle(card.querySelector('.primary'));
      return [getComputedStyle(card).backgroundColor,field.height,field.borderRadius,field.color,
        field.backgroundColor,button.backgroundColor,button.color];
    });
    await until(async()=>JSON.stringify(await actual())===JSON.stringify(expected),'账户界面与基座的'+label+'控件不一致');
    const lockedLogin=await account(app,page,'family','synthetic-bob',{authenticate:false});
    await lockedLogin.wait('登录你的空间');
    const form=lockedLogin.panel.locator('#login');
    const loginPalette=await form.evaluate(el=>{
      const field=getComputedStyle(el.elements.username),button=getComputedStyle(el.querySelector('button[type=submit]'));
      return [field.color,button.backgroundColor,button.color];
    });
    assert.deepEqual(loginPalette,[expected[3],expected[5],expected[6]],'账户登录表单须使用基座'+label+'颜色');
    await account(app,page,'enterprise','synthetic-reviewer');
    await reviewer.click('工作台首页');
    await reviewer.wait('发起 Agent 诊断');
  }
  await page.emulateMedia({colorScheme:null});
  console.log('实名账户键盘切换、基座手动深浅色、两域登录及已登录控件对照通过。');
}
async function login(g,state,role,landing) {
  await g.wait('登录你的空间');
  const sub=['reviewer','analyst'].includes(role)?'enterprise/config':'config';
  const file=path.join(state,sub,role+'.password');
  assert.equal(fs.statSync(file).mode & 0o077,0);
  const form=g.panel.locator('form#login');
  await form.locator('[name=username]').fill('synthetic-'+role);
  await form.locator('[name=password]').fill(fs.readFileSync(file,'utf8').trim());
  await form.getByRole('button',{name:'登录',exact:true}).click();
  await until(async()=>await g.panel.getAttribute('data-account-username')==='synthetic-'+role && await g.surface.isVisible(),
    '服务端未确认账户 '+role);
  await assertNativePanel(g.page,g);
  if(landing)await g.wait(landing);
}
async function stop(app) {
  const child=app.process();
  const exited=new Promise(resolve=>child.once('exit',resolve));
  await app.evaluate(({app,dialog})=>{
    dialog.showMessageBox=async()=>({response:0});
    setTimeout(()=>app.quit(),30);
  });
  await Promise.race([exited,delay(9000)]);
  if(child.exitCode===null && child.signalCode===null)await app.close();
}
async function switchBundle(app,home,id,enable) {
  // Use the pinned desktop's real recovery UI so the Host is stopped before it edits the Profile.
  const opened=await app.evaluate(({Menu})=>{
    function find(items) {
      for(const item of items) {
        if(/^(恢复助手|Recovery Assistant)/i.test(item.label)) return item;
        const nested=item.submenu && find(item.submenu.items);
        if(nested) return nested;
      }
    }
    const item=find(Menu.getApplicationMenu().items);
    if(!item?.enabled) return false;
    setTimeout(()=>item.click(item),30);
    return true;
  });
  assert.ok(opened,'找不到 DSH 恢复助手');
  const recovery=await until(()=>app.windows().find(p=>p.url().includes('#recovery')),'恢复助手未启动');
  await recovery.getByRole('tab',{name:/插件管理|Plugin management/i}).click();
  const action=enable?'enable':'disable';
  await recovery.locator('a[href="dsh-recovery://preview-'+action+'?id='+id+'"]').click();
  const manifest=path.join(home,'profiles/cios/package.json');
  await until(()=>JSON.parse(fs.readFileSync(manifest)).dsh.profile.bundles.includes(id)===enable,'插件选择未保存');
}

async function privateProbe(g,path) {
  return g.probe(path);
}

async function currentPartitionStatus(app,page,g) {
  const info=await g.transportInfo(),partition=info.partition,url=new URL('/api/me',info.url).href;
  return ()=>app.evaluate(async({session},{partition,url})=>(await session.fromPartition(partition)
    .fetch(url,{credentials:'include',cache:'no-store'})).status,{partition,url});
}

async function saveProbeNote(g,text) {
  const account=await privateProbe(g,'/api/me');
  assert.equal(account.status,200);
  const list='/api/spaces/'+account.body.space+'/resources';
  const before=await privateProbe(g,list);
  assert.equal(before.status,200);
  await g.click('我的能力');
  await g.click('保存私人输入');
  await g.run((root,value)=>{root.querySelector('dialog textarea').value=value;},text);
  await g.click('保存到我的空间');
  await g.wait('已保存，可以选择组件运行');
  const after=await privateProbe(g,list);
  assert.equal(after.status,200);
  const created=after.body.ids.filter(id=>!before.body.ids.includes(id));
  assert.equal(created.length,1);
  return {url:list+'/'+created[0],item:{id:created[0],text}};
}

// A separate, real login allows negative API assertions across a desktop account switch.
async function independentAPI(member) {
  const origin=new URL((await member.transportInfo()).url).origin;
  const client=await request.newContext({baseURL:origin,extraHTTPHeaders:{Origin:origin}});
  const state=fixtureStates.get(member.app);
  const config=member.domain==='enterprise'?'enterprise/config':'config';
  const role=member.username.replace(/^synthetic-/,'');
  const password=fs.readFileSync(path.join(state,config,role+'.password'),'utf8').trim();
  try {
    const {csrfToken}=await (await client.get('/api/session')).json();
    const login=await client.post('/api/login',{data:{username:member.username,password},headers:{'X-CSRFToken':csrfToken}});
    assert.equal(login.status(),200);
    const token=(await login.json()).csrfToken;
    return {get:path=>client.get(path),post:(path,body)=>client.post(path,{data:body,headers:{'X-CSRFToken':token}}),
      close:()=>client.dispose()};
  } catch(error) {await client.dispose();throw error;}
}

async function checkDelegation(app,page) {
  let reviewer=await account(app,page,'enterprise','synthetic-reviewer');
  await reviewer.click('空间与成员');
  await reviewer.click('授予 Agent 管理员');
  await reviewer.click('确认授予');
  await reviewer.wait('synthetic-analyst 已获得本空间的 Agent 管理权限。');
  let analyst=await account(app,page,'enterprise','synthetic-analyst');
  await analyst.click('身份与权限');
  const permissions=page.getByRole('dialog',{name:'身份与权限'});
  await permissions.getByText(/Agent 管理员/).first().waitFor();
  await page.keyboard.press('Escape');
  await permissions.waitFor({state:'hidden'});
  const identity=await privateProbe(analyst,'/api/identity');
  assert.equal(identity.body.username,'synthetic-analyst');
  const group=identity.body.spaces.find(space=>space.role==='agent-manager');
  assert.ok(group.permissions.includes('agents.manage'));
  assert.equal(group.permissions.includes('roles.assign'),false);
  const groupPath='/api/groups/'+group.id;
  const membership=(await privateProbe(analyst,'/api/groups')).body.groups.find(g=>g.id===group.id).membership;
  const independent=await independentAPI(analyst);
  try {
    assert.equal((await independent.post(groupPath+'/members/'+membership+'/role',{role:'agent-manager'})).status(),403);
    await analyst.click('Agent 插件');
    await analyst.wait('从文件安装');
    const catalogUrl=groupPath+'/agent-plugins';
    const item=(await privateProbe(analyst,catalogUrl)).body.plugins.find(p=>p.id==='scenario-scheduler');
    const command={id:item.id,version:item.version,enabled:'yes'};
    assert.equal((await independent.post(catalogUrl,command)).status(),200);
    reviewer=await account(app,page,'enterprise','synthetic-reviewer');
    await reviewer.click('空间与成员');
    await reviewer.click('撤销 Agent 管理员');
    await reviewer.click('确认撤销');
    await reviewer.wait('synthetic-analyst 的 Agent 管理权限已撤销。');
    analyst=await account(app,page,'enterprise','synthetic-analyst');
    await analyst.click('Agent 插件');
    await analyst.wait('scenario-scheduler');
    assert.doesNotMatch(await analyst.text(),/从文件安装/);
    assert.equal((await privateProbe(analyst,catalogUrl)).body.canManage,false);
    assert.equal((await independent.post(catalogUrl,command)).status(),403);
  } finally {await independent.close();}
}

// Run from the same DSH recovery surface a member would use. Each restart re-reads its profile.
async function appPluginLifecycle(app,page,reviewer,state,home,restart) {
  await reviewer.click('Agent 插件');
  await reviewer.wait('scenario-scheduler');
  const mine=await saveProbeNote(reviewer,'合成复核人 · 桌面插件隔离验证');
  const oldId=(await reviewer.transportInfo()).id;
  const previousStatus=await currentPartitionStatus(app,page,reviewer);
  assert.equal(await previousStatus(),200);
  const accountNav=page.getByRole('navigation',{name:'账户管理'});
  await accountNav.getByLabel('登录域').selectOption('enterprise');
  assert.equal(await accountNav.getByRole('tab',{name:'企业 · synthetic-analyst',exact:true}).count(),0);
  const logout=new URL('/api/logout',(await reviewer.transportInfo()).url).href;
  // Pause the original logout request, unchanged, until the host UI has completely removed private controls.
  await app.evaluate(async({webContents},{id,url})=>{
    const source=webContents.fromId(id);
    source.debugger.attach();
    source.debugger.on('message',(_event,method,params)=>{
      if(method==='Fetch.requestPaused' && params.request.url===url)source.ciosHeldLogout=params.requestId;
    });
    await source.debugger.sendCommand('Fetch.enable',{patterns:[{urlPattern:url,requestStage:'Request'}]});
  },{id:oldId,url:logout});
  const oldRoot=await reviewer.surface.evaluateHandle(host=>host.shadowRoot);
  try {
    await accountNav.getByRole('button',{name:'添加账户',exact:true}).click();
    await until(()=>app.evaluate(({webContents},id)=>Boolean(webContents.fromId(id)?.ciosHeldLogout),oldId),'未进入真实注销请求');
    await page.getByText('正在确认当前账户已退出…',{exact:true}).waitFor();
    assert.equal(await oldRoot.evaluate(root=>root.querySelectorAll('#content,button,dialog').length),0,'注销确认前旧账户的业务控件必须销毁');
    assert.equal(await page.locator('[data-cios-surface],form#login').count(),0,'注销确认前不可操作旧账户或登录其他人');
    assert.equal(await previousStatus(),200,'服务端会话应等待真实注销');
  } finally {
    await oldRoot.dispose();
    await app.evaluate(async({webContents},id)=>{
      const source=webContents.fromId(id);
      if(!source || !source.debugger.isAttached())return;
      if(source.ciosHeldLogout)await source.debugger.sendCommand('Fetch.continueRequest',{requestId:source.ciosHeldLogout});
      if(source.debugger.isAttached())source.debugger.detach();
    },oldId);
  }
  let analyst=await readActiveAccount(app,page,'enterprise','synthetic-analyst',false);
  await analyst.wait('登录你的空间');
  assert.equal((await privateProbe(analyst,'/api/me')).status,401);
  assert.equal(await app.evaluate(({webContents},id)=>Boolean(webContents.fromId(id)),oldId),false);
  assert.equal(await previousStatus(),401);
  await login(analyst,state,'analyst');
  const theirs=await saveProbeNote(analyst,'合成分析员 · 桌面插件隔离验证');
  assert.notEqual(mine.url,theirs.url);
  for(const [username,own,other] of [['synthetic-analyst',theirs,mine],['synthetic-reviewer',mine,theirs]]) {
    const member=await account(app,page,'enterprise',username);
    assert.deepEqual(await privateProbe(member,own.url),{status:200,body:own.item});
    assert.deepEqual(await privateProbe(member,other.url),{status:404,body:{error:'not_found'}});
  }
  await checkDelegation(app,page);
  analyst=await account(app,page,'enterprise','synthetic-analyst');
  await analyst.click('退出');
  await analyst.wait('登录你的空间');
  assert.equal((await privateProbe(analyst,'/api/me')).status,401);
  reviewer=await account(app,page,'enterprise','synthetic-reviewer');
  assert.deepEqual(await privateProbe(reviewer,mine.url),{status:200,body:mine.item});

  const decisionGoal='请从手机钥匙 BLE 连接日志核对超时，供插件恢复验收。';
  await reviewer.click('协作目标');
  await reviewer.click('三个 Agent 协作诊断');
  await reviewer.surface.locator('dialog input:not([type=checkbox])').first().fill(decisionGoal);
  await reviewer.click('提交诊断目标');
  await reviewer.wait('三个 Agent 的处理记录');
  analyst=await account(app,page,'enterprise','synthetic-analyst');
  await openReport(analyst,decisionGoal);
  await analyst.click('选择日志并授权');
  await analyst.click('同意分析并交付摘要');
  await analyst.wait('诊断摘要已交给 synthetic-reviewer 复核');
  reviewer=await account(app,page,'enterprise','synthetic-reviewer');
  await openReport(reviewer,decisionGoal);
  await reviewer.click('验收这份报告');
  await reviewer.click('确认验收');
  await reviewer.click('拟定诊断后续行动');
  await reviewer.click('提交全员会签');
  await reviewer.wait('同意本轮议案');

  const family=await account(app,page,'family','synthetic-alice');
  await family.click('家庭手记');
  await family.wait('私人笔记');
  assert.equal(await family.surface.getAttribute('data-view'),'family');
  await family.click('＋ 写笔记');
  await family.run(root=>{root.querySelector('dialog textarea').value='家庭插件合成离线笔记';});
  await family.click('保存私人笔记');
  await family.wait('家庭插件合成离线笔记');
  const nav=page.getByRole('navigation',{name:'账户管理'});
  await nav.getByRole('button',{name:'移除账户',exact:true}).click();
  await until(async()=>!(await nav.getByRole('tab',{name:'家庭 · synthetic-alice',exact:true}).count()) &&
    !(await page.locator('webview').count()),'已移除的登录入口或会话仍可见');
  const reopened=await account(app,page,'family','synthetic-alice');
  await reopened.click('家庭手记');
  await reopened.wait('家庭插件合成离线笔记');
  const aliceSpace=(await privateProbe(reopened,'/api/me')).body.space;
  const notesUrl='/api/spaces/'+aliceSpace+'/resources';
  const note=(await privateProbe(reopened,notesUrl)).body.ids[0];
  assert.ok(note);
  const bob=await account(app,page,'family','synthetic-bob');
  const bobIdentity=await privateProbe(bob,'/api/identity');
  assert.equal(bobIdentity.body.domain,'family');
  assert.equal(bobIdentity.body.username,'synthetic-bob');
  assert.deepEqual(await privateProbe(bob,notesUrl+'/'+note),{status:404,body:{error:'not_found'}});

  // For every bundle, a different feature still works, and a real saved item survives the restart.
  const features=[
    {id:'cios-agent-manager',entry:'Agent 插件',ready:'scenario-scheduler'},
    {id:'cios-spaces',entry:'空间与成员',ready:'我的邀请地址'},
    {id:'cios-components',entry:'我的能力',ready:'获准使用的组件'},
    {id:'cios-collaboration',entry:'协作目标',ready:decisionGoal},
    {id:'cios-family-notebook',entry:'家庭手记',ready:'家庭插件合成离线笔记',family:true},
    {id:'cios-diagnostic-cases',entry:'查询诊断经验',prepare:g=>g.click('协作目标'),ready:'查询案例'},
    {id:'cios-decisions',entry:'同意本轮议案',prepare:g=>openReport(g,decisionGoal),ready:'核对后会签'}
  ];
  for(const feature of features) {
    for(const enabled of [false,true]) {
      await switchBundle(app,home,feature.id,enabled);
      app=await restart();page=await panel(app);
      assert.equal(await page.locator('webview').count(),0,'重新启动须先选择要登录的账户');
      const user=feature.family?'synthetic-alice':'synthetic-reviewer';
      const member=await account(app,page,feature.family?'family':'enterprise',user,{authenticate:false});
      assert.equal((await privateProbe(member,'/api/me')).status,401);
      await login(member,state,user.replace('synthetic-',''));
      // Force a different page to load completely before checking the optional controls.
      const other=feature.id==='cios-spaces'?'Agent 插件':'空间与成员';
      await member.click(other);
      await member.wait(other==='Agent 插件'?'scenario-scheduler':'我的邀请地址');
      if(feature.prepare)await feature.prepare(member);
      if(feature.id==='cios-diagnostic-cases')await member.wait('三个 Agent 协作诊断');
      if(feature.id==='cios-decisions')await member.wait(enabled?'第 1 轮议案':'查看议案和执行任务，请在桌面插件中启用多人会签。');
      const entry=member.panel.getByRole('button',{name:feature.entry,exact:true})
        .or(member.panel.getByRole('link',{name:feature.entry,exact:true}));
      if(enabled) {
        await entry.click();await member.wait(feature.ready);
      } else {
        assert.equal(await entry.count(),0,feature.id+' 停用后仍有可操作入口');
        if(feature.id==='cios-collaboration')assert.equal(await member.panel.getByRole('button',{name:'工作台首页',exact:true}).count(),0);
      }
      if(!feature.family)assert.deepEqual(await privateProbe(member,mine.url),{status:200,body:mine.item});
    }
    console.log('独立停用并恢复 '+feature.id+'，已有成员数据已回读。');
  }
  await switchBundle(app,home,'cios-accounts',false);
  app=await restart();page=await desktopWindow(app);
  await page.getByText(/请在插件管理中启用「CIOS 多用户账户」/).waitFor();
  assert.equal(await page.locator('webview').count(),0);
  await openModelSettings(app);
  await page.getByRole('region',{name:'基座默认模型'}).waitFor();
  await page.keyboard.press('Escape');
  await switchBundle(app,home,'cios-accounts',true);
  app=await restart();page=await panel(app);
  reviewer=await account(app,page,'enterprise','synthetic-reviewer');

  assert.deepEqual(await privateProbe(reviewer,mine.url),{status:200,body:mine.item});
  console.log('两域四个实名账户、切换前注销、双向私有数据隔离、空间管理员授予撤销、家庭手记和桌面插件停启恢复通过。');
  return {page,reviewer};
}
async function askProgress(page,question,expected) {
  const input=page.locator('[data-composer-input][contenteditable=true]:visible');
  await input.waitFor({timeout:30000});
  await input.fill(question);
  await input.press('Enter');
  await page.getByText(expected,{exact:false}).last().waitFor({timeout:30000});
}
async function reportProgress(page,g,question,expected) {
  await g.click('在对话中查看进度');
  await askProgress(page,question,expected);
  await page.getByRole('button',{name:'CIOS 工作台',exact:true}).last().click();
}

async function switchAfterReceipt(app,page,reviewer,version,delayMount=false) {
  const oldStatus=await currentPartitionStatus(app,page,reviewer);
  assert.equal(await oldStatus(),200);
  await reviewer.click('在对话中查看进度');
  await askProgress(page,'签收了吗？','当前签收版本 '+version.split(' ')[1]);
  if(delayMount) {
    // Playwright routing does not intercept DSH's custom scheme. Delay one real fetch in the renderer.
    await page.evaluate(()=>{
      const fetch=window.fetch;
      window.ciosDelayedDiscovery=false;
      window.fetch=async function(input,...rest) {
        const url=new URL(input instanceof Request?input.url:input,location.href);
        if(url.pathname==='/cios/domains/enterprise') {
          window.fetch=fetch;
          window.ciosDelayedDiscovery=true;
          await new Promise(resolve=>setTimeout(resolve,900));
        }
        return fetch.call(window,input,...rest);
      };
    });
  }
  await page.getByRole('button',{name:'CIOS 工作台',exact:true}).last().click();
  await page.getByRole('tab',{name:'家庭 · synthetic-alice',exact:true}).click();
  // Read the newly selected account without clicking the tab a second time.
  const family=await readActiveAccount(app,page,'family','synthetic-alice',false);
  if(delayMount)assert.ok(await page.evaluate(()=>window.ciosDelayedDiscovery),'专项未经过源账户重新挂载窗口');
  await family.wait('登录你的空间');
  assert.equal(await oldStatus(),401,'刚退出的企业身份仍可访问其空间');
  assert.equal((await privateProbe(family,'/api/me')).status,401);
  await login(family,fixtureStates.get(app),'alice');
  assert.equal((await privateProbe(family,'/api/identity')).body.username,'synthetic-alice');
  return family;
}
async function nativeGoal(page,g,goal,expectedProgress,returnToSettings) {
  await g.click('打开原生协作对话');
  const input=page.locator('[data-composer-input][contenteditable=true]:visible');
  await input.waitFor({timeout:30000}).catch(async err=>{
    throw Error(err.message+' · '+await page.locator('body').innerText().then(t=>t.slice(-1000)));
  });
  await input.fill(goal);
  await input.press('Enter');
  const outcome=page.getByText(/已分发至 2 位成员的工作台|请直接输入一条文字目标|本机模型暂时无法完成|分发未确认|请从已登录的 CIOS 工作台打开|登录工作台，从目标所属空间|当前空间缺少/).first();
  await outcome.waitFor({timeout:150000});
  assert.match(await outcome.innerText(),/已分发至 2 位成员的工作台/);
  assert.ok(await page.getByText(goal,{exact:true}).count());
  if(expectedProgress)await askProgress(page,'进展如何？',expectedProgress);
  if(returnToSettings)await returnToSettings();
  else await page.getByRole('button',{name:'CIOS 工作台',exact:true}).last().click();
}
async function openReport(g,goal) {
  await g.click('协作目标');
  await until(()=>g.run((root,text)=>{
    const row=[...root.querySelectorAll('.row')].find(n=>n.innerText.includes(text) &&
      [...n.querySelectorAll('button')].some(b=>b.textContent==='查看报告'));
    const button=row && [...row.querySelectorAll('button')].find(b=>b.textContent==='查看报告');
    if(button)button.click();
    return Boolean(button);
  },goal),'目标未抵达此成员的工作台');
}
async function prepareInput(g,note) {
  const report=await g.run(root=>root.host.dataset.route);
  await g.click('新增本次资料');
  await g.run((root,text)=>{root.querySelector('dialog textarea').value=text;},note);
  await g.click('保存到我的空间');
  await g.wait('请核对原文，再确认本次授权');
  assert.equal(await g.run(root=>root.host.dataset.route),report);
  assert.equal(await g.run(root=>root.querySelector('dialog .private-input-field pre').textContent),note);
}
async function importOfflineModel(app,file) {
  // Supply only the OS file choice. The installed menu, importer, model probe and catalog are real.
  return app.evaluate(async ({app,dialog},file)=>{
    const item=app.dock.getMenu().getMenuItemById('cios-tools').submenu.items
      .find(i=>i.label==='导入离线模型…');
    const {showOpenDialog,showMessageBox,showErrorBox}=dialog;
    try {
      dialog.showOpenDialog=async()=>({canceled:false,filePaths:[file]});
      return await new Promise((resolve,reject)=>{
        dialog.showMessageBox=async options=>{resolve(options.detail.split('\n')[0]);return {response:0};};
        dialog.showErrorBox=(_title,message)=>reject(Error(message));
        item.click(item);
      });
    } finally {Object.assign(dialog,{showOpenDialog,showMessageBox,showErrorBox});}
  },path.resolve(file));
}
async function chooseOfflineModel(app,page,name) {
  await openModelSettings(app);
  const settings=page.getByRole('region',{name:'基座默认模型'});
  await settings.getByLabel('默认提供方').selectOption('cios-offline');
  await settings.getByLabel('默认模型',{exact:true}).selectOption({label:name});
  await settings.getByRole('button',{name:'保存基座默认模型'}).click();
  await settings.getByText('已保存基座默认模型。').waitFor();
  await settings.getByText('当前模型 · CIOS 离线 / '+name,{exact:true}).waitFor();
  await page.keyboard.press('Escape');
}
async function verifyBaseConversation(page) {
  await page.getByRole('button',{name:/新建会话|新会话/}).filter({visible:true}).first().click();
  const welcome=page.getByText('探索未至之境',{exact:true});
  await welcome.waitFor();
  await page.getByRole('button',{name:/Qwen2.5-1.5B-Instruct Q4_K_M/}).filter({visible:true}).first().waitFor();
  const input=page.locator('[data-composer-input][contenteditable=true]:visible');
  const question='只用阿拉伯数字回答，7 加 5 等于多少？';
  // Opening a workspace can replace the previous draft editor. Submit only from the ready blank view.
  for (let attempt=0;attempt<2;attempt++) {
    if(!await welcome.isVisible())break;
    await input.fill(question);
    await input.press('Enter');
    if(await welcome.waitFor({state:'hidden',timeout:5000}).then(()=>true,()=>false))break;
  }
  await welcome.waitFor({state:'hidden',timeout:10000});
  const answer=page.locator('p').filter({hasText:/\b12\b/}).last();
  await answer.waitFor({timeout:150000}).catch(async error=>{
    throw Error(error.message+' · '+(await page.locator('body').innerText()).slice(-700));
  });
}
async function authorize(g,goal,note) {
  await openReport(g,goal);
  await g.click('授权我的 Agent');
  await prepareInput(g,note);
  await g.click('确认授权本次任务');
  await until(()=>g.run(root=>!root.querySelector('dialog').open),'授权未返回');
}
async function shareDraft(g) {
  await until(async()=>{
    if((await g.text()).includes('复核我的结果'))return true;
    await g.click('刷新报告');
    await delay(1300);
  },'授权后的后台分工未完成',240000);
  await g.click('复核我的结果');
  await g.wait('仅你可见');
  await g.run(root=>{
    const select=[...root.querySelectorAll('dialog select')].find(s=>[...s.options].some(o=>o.value==='ready'));
    select.value='ready';
  });
  await g.click('确认分享本次结果');
  await until(()=>g.run(root=>!root.querySelector('dialog').open),'本人分享未返回');
}

async function receipt(g,role='reviewer') {
  await g.click('刷新报告');
  await g.click('已验收 · synthetic-'+role);
  await g.wait('报告版本 ');
  return (await g.text()).match(/报告版本 [0-9a-f]{64}/)[0];
}

async function exerciseAgentPlugin(app,page,receipt) {
  const goal='请为两份合成物资清单做交接核验。';
  let reviewer=await account(app,page,'enterprise','synthetic-reviewer');
  await reviewer.click('Agent 插件');
  await reviewer.click('从文件安装');
  const manifest=fs.readFileSync(path.join(__dirname,'../components/agents/handoff-review/manifest.json'),'utf8');
  await reviewer.run((root,text)=>{
    const transfer=new DataTransfer();
    transfer.items.add(new File([text],'manifest.json',{type:'application/json'}));
    root.querySelector('dialog input[type=file]').files=transfer.files;
  },manifest);
  await reviewer.click('查看清单');
  await reviewer.wait('逐项列出交出物品和数量');
  await reviewer.click('确认安装');
  await reviewer.wait('已停用');
  await reviewer.click('启用');
  await reviewer.wait('已启用，可从工作台或原生对话派发目标');
  await reviewer.click('工作台首页');
  await nativeGoal(page,reviewer,goal,'待授权 2');
  reviewer=await account(app,page,'enterprise','synthetic-reviewer');
  await authorize(reviewer,goal,'合成移交清单：水杯 12 个。');
  let analyst=await account(app,page,'enterprise','synthetic-analyst');
  await authorize(analyst,goal,'合成接收清单：水杯 12 个。');
  await shareDraft(analyst);
  reviewer=await account(app,page,'enterprise','synthetic-reviewer');
  await openReport(reviewer,goal);
  await shareDraft(reviewer);
  await reviewer.click('验收这份报告');
  await reviewer.click('确认验收');
  const version=await receipt(reviewer);
  await reviewer.click('Agent 插件');
  await until(()=>reviewer.run(root=>{
    const row=[...root.querySelectorAll('.row')].find(r=>r.textContent.includes('handoff-review'));
    const stop=row && [...row.querySelectorAll('button')].find(b=>b.textContent==='停用');
    if(stop)stop.click();
    return Boolean(stop);
  }),'已安装 Agent 缺少停用入口');
  await reviewer.wait('已停止接收新目标');
  await reviewer.click('工作台首页');
  await reviewer.wait('分发协作目标');
  await reviewer.run((root,g)=>{root.querySelector('.desk-composer input').value=g;},goal);
  await reviewer.click('分发协作目标');
  await reviewer.wait('匹配的 Agent 已停用');
  analyst=await account(app,page,'enterprise','synthetic-analyst');
  await openReport(analyst,goal);
  assert.equal(await receipt(analyst),version);
  console.log('Agent 插件文件安装、启用、原生对话派单、两账户授权执行、停用拒绝新任务与旧回执回读通过。');
}
async function registerReleaseRole(g,role) {
  await g.click('我的能力');
  await g.wait('我在发布核对中的职责');
  await g.run((root,value)=>{
    const form=[...root.querySelectorAll('form')].find(f=>f.innerText.includes('保存发布职责'));
    form.querySelector('select').value=value;
    form.requestSubmit();
  },role);
  await g.wait('已保存本空间的发布职责');
}

async function releaseCheck(app,page,goal,stopAtGap=false) {
  let reviewer=await account(app,page,'enterprise','synthetic-reviewer');
  await registerReleaseRole(reviewer,'changes');
  let analyst=await account(app,page,'enterprise','synthetic-analyst');
  await registerReleaseRole(analyst,'tests');
  reviewer=await account(app,page,'enterprise','synthetic-reviewer');
  await reviewer.click('工作台首页');
  const started=Date.now();
  await nativeGoal(page,reviewer,goal,'授权发布核对清单');
  reviewer=await account(app,page,'enterprise','synthetic-reviewer');
  await openReport(reviewer,goal);
  await reviewer.click('授权发布变更清单');
  await prepareInput(reviewer,'CHG-101 合成界面修改\nCHG-102 合成协作修改');
  await reviewer.click('授权并核对');
  await reviewer.wait('更换发布变更清单');
  analyst=await account(app,page,'enterprise','synthetic-analyst');
  await openReport(analyst,goal);
  await analyst.click('授权测试结果清单');
  await analyst.click('授权并核对');
  await analyst.wait('CHG-102 · 缺少测试记录');
  await analyst.wait('变更清单第 2 行');
  reviewer=await account(app,page,'enterprise','synthetic-reviewer');
  await openReport(reviewer,goal);
  await reviewer.wait('CHG-102 · 缺少测试记录');
  assert.doesNotMatch(await reviewer.text(),/验收这份报告/);
  if(stopAtGap) return;
  analyst=await account(app,page,'enterprise','synthetic-analyst');
  await openReport(analyst,goal);
  await analyst.click('补充测试结果');
  await analyst.click('授权并核对');
  await analyst.wait('CHG-102 · 通过');
  reviewer=await account(app,page,'enterprise','synthetic-reviewer');
  await openReport(reviewer,goal);
  await reviewer.wait('变更清单第 2 行 · 测试清单第 2 行');
  await reviewer.click('验收这份报告');
  await reviewer.click('确认验收');
  await reviewer.click('已验收 · synthetic-reviewer');
  const signed=(await reviewer.text()).match(/报告版本 ([0-9a-f]{64})/)[1];
  await reportProgress(page,reviewer,'签收了吗？','当前签收版本 '+signed);
  console.log('发布核对桌面验收通过：同一原生入口选中发布工具，CHG-102 缺项阻止签收，补证后回执一致。'
    +' 已登记职责后，复核人授权与签收各一次，清单提供者授权与补证各一次。自动化用时 '+((Date.now()-started)/1000).toFixed(1)+' 秒。');
}

// Use the same two synthetic seats and missing change to compare the existing manual path.
async function exerciseScheduler(app,page,receipt) {
  const goal='请核对本轮发布变更和测试结果，同时从手机钥匙连接日志中找出超时线索。';
  const branch=async (g,name)=>{
    await openReport(g,goal);
    await g.wait('跨 Agent 分工与证据');
    await until(()=>g.run((root,text)=>{
      const row=[...root.querySelectorAll('.row')].find(r=>r.innerText.includes(text) &&
        [...r.querySelectorAll('button')].some(b=>b.textContent==='查看分工与证据'));
      const btn=row?.querySelector('button');
      if(btn)btn.click();
      return Boolean(btn);
    },name),'缺少分工入口 '+name);
    await g.wait('返回跨 Agent 总报告');
  };
  let reviewer=await account(app,page,'enterprise','synthetic-reviewer');
  await reviewer.click('工作台首页');
  await nativeGoal(page,reviewer,goal,'跨 Agent 分工已完成 0 / 2 项');
  reviewer=await account(app,page,'enterprise','synthetic-reviewer');
  await branch(reviewer,'发布核对');
  await reviewer.click('授权发布变更清单');
  await reviewer.click('授权并核对');
  await reviewer.wait('更换发布变更清单');
  let analyst=await account(app,page,'enterprise','synthetic-analyst');
  await branch(analyst,'Digital Key');
  await analyst.click('选择日志并授权');
  await prepareInput(analyst,fs.readFileSync(path.join(__dirname,'../components/digital-key/example.jsonl'),'utf8').trimEnd());
  await analyst.click('同意分析并交付摘要');
  await analyst.wait('DKRA-IOS-001（L1）');
  await branch(analyst,'发布核对');
  await analyst.click('授权测试结果清单');
  await analyst.click('授权并核对');
  await analyst.wait('CHG-102 · 缺少测试记录');
  await analyst.click('返回跨 Agent 总报告');
  await analyst.wait('缺失或未通过 1 项');
  reviewer=await account(app,page,'enterprise','synthetic-reviewer');
  await openReport(reviewer,goal);
  await reviewer.wait('验证 Agent 已独立复算日志证据');
  assert.doesNotMatch(await reviewer.text(),/验收这份报告/);
  analyst=await account(app,page,'enterprise','synthetic-analyst');
  await branch(analyst,'发布核对');
  await analyst.click('补充测试结果');
  await analyst.click('授权并核对');
  await analyst.wait('CHG-102 · 通过');
  reviewer=await account(app,page,'enterprise','synthetic-reviewer');
  await openReport(reviewer,goal);
  await reviewer.wait('缺失或未通过 0 项');
  await reviewer.click('验收这份报告');
  await reviewer.click('确认验收');
  const version=await receipt(reviewer);
  analyst=await account(app,page,'enterprise','synthetic-analyst');
  await openReport(analyst,goal);
  assert.equal(await receipt(analyst),version);
  reviewer=await account(app,page,'enterprise','synthetic-reviewer');
  await reviewer.click('Agent 插件');
  const toggle=async label=>until(()=>reviewer.run((root,label)=>{
    const row=[...root.querySelectorAll('.row')].find(r=>r.innerText.includes('scenario-scheduler'));
    const btn=row && [...row.querySelectorAll('button')].find(b=>b.textContent===label);
    if(btn)btn.click();
    return Boolean(btn);
  },label),'调度插件未显示'+label);
  await toggle('停用');
  await reviewer.wait('已停止接收新目标');
  await reviewer.click('工作台首页');
  await reviewer.wait('分发协作目标');
  await reviewer.run((root,goal)=>{root.querySelector('.desk-composer input').value=goal;},goal);
  await reviewer.click('分发协作目标');
  await reviewer.wait('本空间的场景调度 Agent 已停用');
  await openReport(reviewer,goal);
  assert.equal(await receipt(reviewer),version);
  await reviewer.click('Agent 插件');
  await toggle('启用');
  await reviewer.wait('已启用，可从工作台或原生对话派发目标');
  console.log('跨 Agent 原生对话通过：两条分工、逐项授权、真实日志复算、缺项补正、双方同版签收及调度插件独立启停。');
  return {goal,version};
}

async function manualReleaseBaseline(app,page) {
  const title='合成发布核对 · 手工对照';
  const started=Date.now();
  let reviewer=await account(app,page,'enterprise','synthetic-reviewer');
  await reviewer.click('协作目标');
  await reviewer.click('发起协作目标');
  await reviewer.wait('创建目标');
  await reviewer.run((root,value)=>{
    const form=root.querySelector('dialog form');
    form.querySelector('input:not([type=number]):not([type=checkbox])').value=value;
    form.querySelector('input[type=checkbox]').checked=true;
  },title);
  await reviewer.click('创建目标');
  async function contribute(g,state,summary) {
    await g.click('提交我的进展');
    await g.wait('确认分享给参与者');
    await g.run((root,[state,summary])=>{
      const form=root.querySelector('dialog form');
      form.querySelector('select').value=state;
      form.querySelector('textarea').value=summary;
    },[state,summary]);
    await g.click('确认分享给参与者');
    await g.wait(summary);
  }
  await contribute(reviewer,'ready','CHG-101、CHG-102 均要求验证。');
  const analyst=await account(app,page,'enterprise','synthetic-analyst');
  await openReport(analyst,title);
  await contribute(analyst,'blocked','手工对照发现 CHG-102 缺少测试记录。');
  await contribute(analyst,'ready','补证后手工对照，CHG-101 和 CHG-102 均通过。');
  reviewer=await account(app,page,'enterprise','synthetic-reviewer');
  await openReport(reviewer,title);
  await reviewer.click('验收这份报告');
  await reviewer.click('确认验收');
  await reviewer.wait('已验收 · synthetic-reviewer');
  console.log('相同清单的通用手工目标通过：发起人选人并创建、两人填写三份陈述、发起人签收。'
    +' 自动化用时 '+((Date.now()-started)/1000).toFixed(1)+' 秒，预写陈述不包含人的阅读和判断时间。');
}

async function main() {
  if(!wheel)throw Error('需要提供 CIOS.app 和 Digital Key 0.5.0 wheel');
  const index=process.argv.indexOf('--offline-model');
  const file=index<0 ? null : fs.realpathSync(process.argv[index+1]);
  const bundled='Qwen2.5-1.5B-Instruct Q4_K_M';
  const home=fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(),'cios-dsh-')));
  const state=path.join(home,'workspace');
  let app;
  const launch=async(args=[])=>{
    const instance=await _electron.launch({executablePath:path.join(bundle,'Contents/MacOS/CIOS'),
      args:['--cios-profile='+home,...args],timeout:90000});
    bindFixtureState(instance,state);
    return instance;
  };
  try {
    app=await launch(['--cios-wheel='+path.resolve(wheel)]);
    let page=await panel(app);
    await plugins(page,home);
    let reviewer=await account(app,page,'enterprise','synthetic-reviewer',{authenticate:false});
    await reviewer.wait('登录你的空间');
    await openModelSettings(app);
    await page.getByRole('region',{name:'基座默认模型'}).waitFor();
    assert.match(await reviewer.text(),/登录你的空间/);
    await page.keyboard.press('Escape');

    await login(reviewer,state,'reviewer');
    if(process.argv.includes('--chat-switch-only')) {
      await account(app,page,'family','synthetic-alice');
      await manualReleaseBaseline(app,page);
      reviewer=await account(app,page,'enterprise','synthetic-reviewer');
      const version=await receipt(reviewer);
      await switchAfterReceipt(app,page,reviewer,version,true);
      console.log('原生对话读到真实签收版本，返回后一次点击切换账户，注销企业身份并经家庭账户重新认证。');
      return;
    }
    if(process.argv.includes('--appearance-only')) {
      await checkWorkbenchAppearance(app,page,reviewer);
      return;
    }
    if(process.argv.includes('--scheduler-only')) {
      await registerReleaseRole(reviewer,'changes');
      const analyst=await account(app,page,'enterprise','synthetic-analyst');

      await registerReleaseRole(analyst,'tests');
      const scheduled=await exerciseScheduler(app,page,receipt);
      await stop(app);app=null;
      app=await launch();page=await panel(app);
      reviewer=await account(app,page,'enterprise','synthetic-reviewer');

      await openReport(reviewer,scheduled.goal);
      assert.equal(await receipt(reviewer),scheduled.version);
      console.log('独立配置重启后已回读相同总回执。');
      return;
    }
    const restart=async()=>{
      await stop(app);
      app=null;
      app=await launch();
      return app;
    };
    ({page,reviewer}=await appPluginLifecycle(app,page,reviewer,state,home,restart));
    if(process.argv.includes('--app-plugins-only'))return;
    await checkWorkbenchAppearance(app,page,reviewer);
    await reviewer.click('我的能力');
    await reviewer.wait('获准使用的组件');
    assert.doesNotMatch(await reviewer.text(),/使用此离线模型|使用 DSH 默认模型/);
    await reviewer.click('工作台首页');
    const diagnosis='请从这份手机钥匙连接记录里找出超时线索，交给我复核。';
    await nativeGoal(page,reviewer,diagnosis,'正在等待本次日志授权或验证结果');
    reviewer=await account(app,page,'enterprise','synthetic-reviewer');
    await openReport(reviewer,diagnosis);
    await reviewer.wait('三个 Agent 的处理记录');
    assert.match(await reviewer.text(),/synthetic-analyst · Digital Key 0.5.0/);
    const hash=await reviewer.run(root=>root.host.dataset.route);
    const analyst=await account(app,page,'enterprise','synthetic-analyst');

    const inboxItem=analyst.surface.locator('.row').filter({hasText:diagnosis}).filter({hasText:'选择日志并授权诊断'});
    await inboxItem.getByRole('button',{name:'去处理',exact:true}).click();
    await analyst.click('选择日志并授权');
    await prepareInput(analyst,fs.readFileSync(path.join(__dirname,'../components/digital-key/example.jsonl'),'utf8').trimEnd());
    await analyst.click('同意分析并交付摘要');
    await analyst.wait('诊断摘要已交给 synthetic-reviewer 复核');
    await account(app,page,'enterprise','synthetic-reviewer');
    await openReport(reviewer,diagnosis);
    await reviewer.click('刷新报告');
    await reviewer.wait('已独立核对日志摘要');
    const report=await reviewer.text();
    assert.match(report,/DKRA-IOS-001（L1）/);
    assert.match(report,/事件数 2 · 会话数 1/);
    assert.doesNotMatch(report,/synthetic-session|connect_timeout/);
    await reviewer.click('验收这份报告');
    await reviewer.click('确认验收');
    const version=await receipt(reviewer);
    await account(app,page,'enterprise','synthetic-analyst');
    await openReport(analyst,diagnosis);
    assert.equal(await receipt(analyst),version);
    await releaseCheck(app,page,'核对本次合成发布的变更和测试结果，告诉我哪项缺验证。');
    await exerciseAgentPlugin(app,page,receipt);
    const scheduled=await exerciseScheduler(app,page,receipt);
    if (process.argv.includes('--compare-manual')) await manualReleaseBaseline(app,page);
    let family=await account(app,page,'family','synthetic-alice');

    const imported=file ? await importOfflineModel(app,file) : null;
    if(imported) {
      assert.match(imported,/^本机 GGUF · .+ · [0-9a-f]{8}$/);
      await chooseOfflineModel(app,page,imported);
    }
    const goal='请两人各自核对自己的物资名称和库存数量并报告。';
    const notes=['合成水杯库存为 36 个。','合成号码布库存为 28 件。'];
    await nativeGoal(page,family,goal,'待授权 2',()=>openModelSettings(app));
    await page.getByRole('region',{name:'基座默认模型'}).waitFor();
    await page.keyboard.press('Escape');
    await page.getByRole('button',{name:'CIOS 工作台',exact:true}).last().click();
    family=await account(app,page,'family','synthetic-alice');
    if(imported) {
      await openReport(family,goal);
      await family.wait(imported);
      await chooseOfflineModel(app,page,bundled);
    }
    await authorize(family,goal,notes[0]);
    assert.doesNotMatch(await family.text(),/复核我的结果|DKRA-IOS-001|synthetic-analyst/);
    const bob=await account(app,page,'family','synthetic-bob');

    await bob.wait('授权我的分工');
    await authorize(bob,goal,notes[1]);
    await shareDraft(bob);
    await account(app,page,'family','synthetic-alice');
    await openReport(family,goal);
    await shareDraft(family);
    await family.click('刷新报告');
    await family.click('验收这份报告');
    await family.click('确认验收');
    await family.wait('已验收 · synthetic-alice');
    const familyVersion=await receipt(family,'alice');
    await account(app,page,'family','synthetic-bob');
    await openReport(bob,goal);
    assert.equal(await receipt(bob,'alice'),familyVersion);
    const familyOrigin=new URL((await bob.transportInfo()).url).origin;
    reviewer=await account(app,page,'enterprise','synthetic-reviewer');
    const origins=[familyOrigin,new URL((await reviewer.transportInfo()).url).origin];
    assert.notEqual(...origins);
    await switchBundle(app,home,'cios-workbench',false);
    await stop(app);app=null;
    for(const origin of origins)await until(async()=>{
      try{await fetch(origin+'/api/session',{signal:AbortSignal.timeout(500)});return false;}catch{return true;}
    },'Host 退出后未释放端口');
    const manifest=path.join(home,'profiles/cios/package.json');
    const countWorkbench=()=>JSON.parse(fs.readFileSync(manifest)).dsh.profile.bundles.filter(n=>n==='cios-workbench').length;
    assert.equal(countWorkbench(),0);
    app=await launch();page=await desktopWindow(app);
    await page.locator('.ducs-rail').waitFor();
    await page.getByRole('button',{name:'远程控制',exact:true}).waitFor();
    assert.equal(await page.getByRole('navigation',{name:'账户管理'}).count(),0);
    await chooseOfflineModel(app,page,bundled);
    assert.equal(await page.getByRole('navigation',{name:'账户管理'}).count(),0);
    await verifyBaseConversation(page);
    console.log('工作台已停用，基座设置保存默认模型，普通原生对话使用离线模型答出 12。');
    assert.equal(await page.evaluate(async()=>(await fetch('/cios/domains/status',{cache:'no-store'})).status),404,
      '停用工作台后不应继续暴露域发现路由');
    await switchBundle(app,home,'cios-workbench',true);
    assert.equal(countWorkbench(),1);
    await stop(app);app=null;
    app=await launch();page=await panel(app);
    await plugins(page,home,true);
    const restored=await account(app,page,'enterprise','synthetic-reviewer');

    await openReport(restored,diagnosis);
    assert.equal(await receipt(restored),version);
    assert.equal(await restored.run(root=>root.host.dataset.route),hash);
    await openReport(restored,scheduled.goal);
    assert.equal(await receipt(restored),scheduled.version);
    const restoredFamily=await account(app,page,'family','synthetic-alice');

    await openReport(restoredFamily,goal);
    await restoredFamily.wait('已验收 · synthetic-alice');
    assert.equal(await receipt(restoredFamily,'alice'),familyVersion);
    await restoredFamily.click('工作台首页');
    await restoredFamily.wait('选择参与成员');
    await restoredFamily.run(root=>{root.querySelector('.desk-composer input').value='请两位家人分别核对下周采购清单并汇总。';});
    await restoredFamily.click('选择参与成员');
    await restoredFamily.wait('用自然语言规划目标');
    await restoredFamily.run(root=>root.querySelector('dialog input[type=checkbox]').click());
    await restoredFamily.click('生成分工草案');
    await restoredFamily.wait('核对分工草案');
    if(imported) await restoredFamily.wait(bundled);
    assert.doesNotMatch(await restoredFamily.text(),/DKRA-IOS-001|synthetic-analyst/);
    const draft=restoredFamily.surface.getByRole('dialog',{name:'核对分工草案'});
    await draft.getByRole('button',{name:'关闭',exact:true}).click();
    await draft.waitFor({state:'hidden'});
    await account(app,page,'enterprise','synthetic-reviewer');
    await restored.click('工作台首页');
    await restored.wait('分发协作目标');
    await restored.run(root=>{root.querySelector('.desk-composer input').value='请核对手机钥匙连接日志中的超时记录。';});
    await restored.click('分发协作目标');
    await restored.wait('三个 Agent 的处理记录');
    assert.match(await restored.text(),/synthetic-analyst · Digital Key 0.5.0/);
    await openReport(restored,diagnosis);
    const signedFamily=await switchAfterReceipt(app,page,restored,version);
    await openReport(signedFamily,goal);
    await reportProgress(page,signedFamily,'签收了吗？','当前签收版本 '+familyVersion.split(' ')[1]);
    const withdrawing=await account(app,page,'family','synthetic-bob');

    await openReport(withdrawing,goal);
    await withdrawing.click('撤回我的授权');
    await withdrawing.click('确认撤回');
    await withdrawing.wait('你的贡献已从报告移除');
    await reportProgress(page,withdrawing,'签收还有效吗？','当前没有有效签收回执');
    if(imported) {
      await chooseOfflineModel(app,page,imported);
      await stop(app);app=null;
      app=await launch();page=await panel(app);
      await openModelSettings(app);
      await page.getByText('当前模型 · CIOS 离线 / '+imported,{exact:true}).waitFor();
      console.log('基座模型选择重启回读，旧任务沿用原模型，新草案使用新模型。');
    }
    console.log('通过：原对话跟进、两域已签回执逐字核对，家庭成员撤回后回执即时失效。');
    console.log('通过：原生聊天输入、家庭双人模型拆解和执行、企业 Digital Key 分发和独立验证、四账户授权、两个签收版本重启回读、工作台插件停用与恢复。');
  } finally {
    if(app)await stop(app);
    fs.rmSync(home,{recursive:true,force:true});
  }
}
if(require.main===module)main().catch(err=>{console.error(err);process.exitCode=1;});
module.exports={independentAPI,until,switchBundle,desktopWindow,panel,account,bindFixtureState,stop,login,nativeGoal,openReport,reportProgress,releaseCheck,importOfflineModel,openModelSettings,chooseOfflineModel,verifyBaseConversation};
