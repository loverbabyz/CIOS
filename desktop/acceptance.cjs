// Exercises real Cordis, DSH main-panel slots, native guest leases, CIOS logins and a signed report.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {setTimeout: delay} = require('node:timers/promises');
const {_electron} = require('playwright-core');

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
// UI driver for a specific sandboxed guest; the production plugin exposes no such interface.
function guest(app,id) {
  const run=(fn,input)=>app.evaluate(({webContents},{id,script})=>
    webContents.fromId(id).executeJavaScript(script),{id,script:'('+fn.toString()+')('+JSON.stringify(input)+')'});
  return {
    run,
    text:()=>run(()=>document.body.innerText),
    wait:fragment=>until(()=>run(s=>document.body.innerText.includes(s),fragment),'席位未显示 '+fragment,140000),
    click:label=>until(()=>run(s=>{
      const btn=[...document.querySelectorAll('button, summary')].find(b=>b.offsetWidth && !b.disabled && b.textContent.trim()===s);
      if(!btn)return false;
      btn.click();
      return true;
    },label),'找不到按钮 '+label)
  };
}
async function desktopWindow(app) {
  await app.firstWindow();
  await until(()=>app.windows().find(page=>page.url().startsWith('dsh-app://app/')),'DSH 主窗口未启动',90000);
  return app.windows().find(p=>p.url().startsWith('dsh-app://app/'));
}
async function panel(app) {
  const page=await desktopWindow(app);
  await page.getByRole('tablist',{name:'切换成员席位'}).waitFor({timeout:120000});
  assert.equal(await page.evaluate(()=>typeof window.dshDesktop?.browser?.acquire),'function');
  await until(()=>app.evaluate(({app})=>Boolean(app.dock.getMenu()?.getMenuItemById('cios-tools'))),'CIOS Dock 菜单未注册');
  return page;
}
async function seat(app,page,label) {
  await page.getByRole('tab',{name:label,exact:true}).click();
  const id=await until(()=>page.evaluate(()=>{
    const view=[...document.querySelectorAll('webview')].find(el=>el.offsetWidth>0 && el.getURL().startsWith('http://127.0.0.1:'));
    return view?.getWebContentsId();
  }),'DSH 未装入 '+label);
  return guest(app,id);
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
  await page.getByRole('navigation',{name:'成员工作台'}).waitFor();
}
async function openModelSettings(app) {
  await until(()=>app.evaluate(({app})=>Boolean(app.dock.getMenu()?.getMenuItemById('cios-model-settings'))),'模型插件未注册 Dock 菜单');
  await app.evaluate(async ({app,dialog})=>{
    const item=app.dock.getMenu().getMenuItemById('cios-model-settings');
    if(!item?.enabled)throw Error('CIOS 菜单缺少模型配置');
    const previous=dialog.showErrorBox;
    try {dialog.showErrorBox=(_title,message)=>{throw Error(message);};await item.click(item);}
    finally {dialog.showErrorBox=previous;}
  });
}

async function checkWorkbenchAppearance(app,page,reviewer) {
  const tabs=page.getByRole('tablist',{name:'切换成员席位'});
  const first=tabs.getByRole('tab',{name:'企业 · 复核人'});
  await first.focus();
  await first.press('End');
  const last=tabs.getByRole('tab',{name:'家庭 · 成员二'});
  await until(()=>last.evaluate(el=>el.matches(':focus') && el.getAttribute('aria-selected')==='true'),
    '键盘未能切换到家庭席位');
  await last.press('Home');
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
    const actual=()=>reviewer.run(()=>{
      const card=document.querySelector('.desk-composer'), field=getComputedStyle(card.querySelector('input'));
      const button=getComputedStyle(card.querySelector('.primary'));
      return [getComputedStyle(card).backgroundColor,field.height,field.borderRadius,field.color,
        field.backgroundColor,button.backgroundColor,button.color];
    });
    await until(async()=>JSON.stringify(await actual())===JSON.stringify(expected),'席位与基座的'+label+'控件不一致');
    const guestLogin=await seat(app,page,'家庭 · 成员二');
    await guestLogin.wait('登录你的空间');
    assert.equal(await guestLogin.run(()=>getComputedStyle(document.documentElement).colorScheme),mode);
    await seat(app,page,'企业 · 复核人');
    await reviewer.wait('发起 Agent 诊断');
  }
  await page.emulateMedia({colorScheme:null});
  console.log('席位键盘切换、基座手动深浅色、两域登录及已登录控件对照通过。');
}
async function login(g,state,role,landing) {
  await g.wait('登录你的空间');
  const sub=['reviewer','analyst'].includes(role)?'enterprise/config':'config';
  const file=path.join(state,sub,role+'.password');
  assert.equal(fs.statSync(file).mode & 0o077,0);
  await g.run(([name,password])=>{
    const form=document.querySelector('form#login');
    form.elements.username.value=name;
    form.elements.password.value=password;
    form.requestSubmit();
  },['synthetic-'+role,fs.readFileSync(file,'utf8').trim()]);
  await g.wait(landing || (sub==='config'?'规划家庭协作':'发起 Agent 诊断'));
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
  await until(()=>g.run(text=>{
    const row=[...document.querySelectorAll('.row')].find(n=>n.innerText.includes(text) &&
      [...n.querySelectorAll('button')].some(b=>b.textContent==='查看报告'));
    const button=row && [...row.querySelectorAll('button')].find(b=>b.textContent==='查看报告');
    if(button)button.click();
    return Boolean(button);
  },goal),'目标未抵达此成员的工作台');
}
async function prepareInput(g,note) {
  const report=await g.run(()=>location.hash);
  await g.click('新增本次资料');
  await g.run(text=>{document.querySelector('dialog textarea').value=text;},note);
  await g.click('保存到我的空间');
  await g.wait('请核对原文，再确认本次授权');
  assert.equal(await g.run(()=>location.hash),report);
  assert.equal(await g.run(()=>document.querySelector('dialog .private-input-field pre').textContent),note);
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
  await until(()=>g.run(()=>!document.querySelector('dialog').open),'授权未返回');
}
async function shareDraft(g) {
  await until(async()=>{
    if((await g.text()).includes('复核我的结果'))return true;
    await g.click('刷新报告');
    await delay(1300);
  },'授权后的后台分工未完成',240000);
  await g.click('复核我的结果');
  await g.wait('仅你可见');
  await g.run(()=>{
    const select=[...document.querySelectorAll('dialog select')].find(s=>[...s.options].some(o=>o.value==='ready'));
    select.value='ready';
  });
  await g.click('确认分享本次结果');
  await until(()=>g.run(()=>!document.querySelector('dialog').open),'本人分享未返回');
}

async function receipt(g,role='reviewer') {
  await g.click('刷新报告');
  await g.click('已验收 · synthetic-'+role);
  await g.wait('报告版本 ');
  return (await g.text()).match(/报告版本 [0-9a-f]{64}/)[0];
}

async function exerciseAgentPlugin(app,page,receipt) {
  const goal='请为两份合成物资清单做交接核验。';
  let reviewer=await seat(app,page,'企业 · 复核人');
  await reviewer.click('Agent 插件');
  await reviewer.click('从文件安装');
  const manifest=fs.readFileSync(path.join(__dirname,'../components/agents/handoff-review/manifest.json'),'utf8');
  await reviewer.run(text=>{
    const transfer=new DataTransfer();
    transfer.items.add(new File([text],'manifest.json',{type:'application/json'}));
    document.querySelector('dialog input[type=file]').files=transfer.files;
  },manifest);
  await reviewer.click('查看清单');
  await reviewer.wait('逐项列出交出物品和数量');
  await reviewer.click('确认安装');
  await reviewer.wait('已停用');
  await reviewer.click('启用');
  await reviewer.wait('已启用，可从工作台或原生对话派发目标');
  await reviewer.click('工作台首页');
  await nativeGoal(page,reviewer,goal,'待授权 2');
  reviewer=await seat(app,page,'企业 · 复核人');
  await authorize(reviewer,goal,'合成移交清单：水杯 12 个。');
  let analyst=await seat(app,page,'企业 · 分析员');
  await authorize(analyst,goal,'合成接收清单：水杯 12 个。');
  await shareDraft(analyst);
  reviewer=await seat(app,page,'企业 · 复核人');
  await shareDraft(reviewer);
  await reviewer.click('验收这份报告');
  await reviewer.click('确认验收');
  const version=await receipt(reviewer);
  await reviewer.click('Agent 插件');
  await until(()=>reviewer.run(()=>{
    const row=[...document.querySelectorAll('.row')].find(r=>r.textContent.includes('handoff-review'));
    const stop=row && [...row.querySelectorAll('button')].find(b=>b.textContent==='停用');
    if(stop)stop.click();
    return Boolean(stop);
  }),'已安装 Agent 缺少停用入口');
  await reviewer.wait('已停止接收新目标');
  await reviewer.click('工作台首页');
  await reviewer.wait('分发协作目标');
  await reviewer.run(g=>{document.querySelector('.desk-composer input').value=g;},goal);
  await reviewer.click('分发协作目标');
  await reviewer.wait('匹配的 Agent 已停用');
  analyst=await seat(app,page,'企业 · 分析员');
  await openReport(analyst,goal);
  assert.equal(await receipt(analyst),version);
  console.log('Agent 插件文件安装、启用、原生对话派单、两席位授权执行、停用拒绝新任务与旧回执回读通过。');
}
async function registerReleaseRole(g,role) {
  await g.click('我的能力');
  await g.wait('我在发布核对中的职责');
  await g.run(value=>{
    const form=[...document.forms].find(f=>f.innerText.includes('保存发布职责'));
    form.querySelector('select').value=value;
    form.requestSubmit();
  },role);
  await g.wait('已保存本空间的发布职责');
}

async function releaseCheck(app,page,goal,stopAtGap=false) {
  let reviewer=await seat(app,page,'企业 · 复核人');
  await registerReleaseRole(reviewer,'changes');
  let analyst=await seat(app,page,'企业 · 分析员');
  await registerReleaseRole(analyst,'tests');
  reviewer=await seat(app,page,'企业 · 复核人');
  await reviewer.click('工作台首页');
  const started=Date.now();
  await nativeGoal(page,reviewer,goal,'授权发布核对清单');
  reviewer=await seat(app,page,'企业 · 复核人');
  await openReport(reviewer,goal);
  await reviewer.click('授权发布变更清单');
  await prepareInput(reviewer,'CHG-101 合成界面修改\nCHG-102 合成协作修改');
  await reviewer.click('授权并核对');
  await reviewer.wait('更换发布变更清单');
  analyst=await seat(app,page,'企业 · 分析员');
  await openReport(analyst,goal);
  await analyst.click('授权测试结果清单');
  await analyst.click('授权并核对');
  await analyst.wait('CHG-102 · 缺少测试记录');
  await analyst.wait('变更清单第 2 行');
  reviewer=await seat(app,page,'企业 · 复核人');
  await openReport(reviewer,goal);
  await reviewer.wait('CHG-102 · 缺少测试记录');
  assert.doesNotMatch(await reviewer.text(),/验收这份报告/);
  if(stopAtGap) return;
  analyst=await seat(app,page,'企业 · 分析员');
  await openReport(analyst,goal);
  await analyst.click('补充测试结果');
  await analyst.click('授权并核对');
  await analyst.wait('CHG-102 · 通过');
  reviewer=await seat(app,page,'企业 · 复核人');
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
    await until(()=>g.run(text=>{
      const row=[...document.querySelectorAll('.row')].find(r=>r.innerText.includes(text) &&
        [...r.querySelectorAll('button')].some(b=>b.textContent==='查看分工与证据'));
      const btn=row?.querySelector('button');
      if(btn)btn.click();
      return Boolean(btn);
    },name),'缺少分工入口 '+name);
    await g.wait('返回跨 Agent 总报告');
  };
  let reviewer=await seat(app,page,'企业 · 复核人');
  await reviewer.click('工作台首页');
  await nativeGoal(page,reviewer,goal,'跨 Agent 分工已完成 0 / 2 项');
  reviewer=await seat(app,page,'企业 · 复核人');
  await branch(reviewer,'发布核对');
  await reviewer.click('授权发布变更清单');
  await reviewer.click('授权并核对');
  await reviewer.wait('更换发布变更清单');
  let analyst=await seat(app,page,'企业 · 分析员');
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
  reviewer=await seat(app,page,'企业 · 复核人');
  await openReport(reviewer,goal);
  await reviewer.wait('验证 Agent 已独立复算日志证据');
  assert.doesNotMatch(await reviewer.text(),/验收这份报告/);
  analyst=await seat(app,page,'企业 · 分析员');
  await branch(analyst,'发布核对');
  await analyst.click('补充测试结果');
  await analyst.click('授权并核对');
  await analyst.wait('CHG-102 · 通过');
  reviewer=await seat(app,page,'企业 · 复核人');
  await openReport(reviewer,goal);
  await reviewer.wait('缺失或未通过 0 项');
  await reviewer.click('验收这份报告');
  await reviewer.click('确认验收');
  const version=await receipt(reviewer);
  analyst=await seat(app,page,'企业 · 分析员');
  await openReport(analyst,goal);
  assert.equal(await receipt(analyst),version);
  reviewer=await seat(app,page,'企业 · 复核人');
  await reviewer.click('Agent 插件');
  const toggle=async label=>until(()=>reviewer.run(label=>{
    const row=[...document.querySelectorAll('.row')].find(r=>r.innerText.includes('scenario-scheduler'));
    const btn=row && [...row.querySelectorAll('button')].find(b=>b.textContent===label);
    if(btn)btn.click();
    return Boolean(btn);
  },label),'调度插件未显示'+label);
  await toggle('停用');
  await reviewer.wait('已停止接收新目标');
  await reviewer.click('工作台首页');
  await reviewer.wait('分发协作目标');
  await reviewer.run(goal=>{document.querySelector('.desk-composer input').value=goal;},goal);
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
  let reviewer=await seat(app,page,'企业 · 复核人');
  await reviewer.click('协作目标');
  await reviewer.click('发起协作目标');
  await reviewer.wait('创建目标');
  await reviewer.run(value=>{
    const form=document.querySelector('dialog form');
    form.querySelector('input:not([type=number]):not([type=checkbox])').value=value;
    form.querySelector('input[type=checkbox]').checked=true;
  },title);
  await reviewer.click('创建目标');
  async function contribute(g,state,summary) {
    await g.click('提交我的进展');
    await g.wait('确认分享给参与者');
    await g.run(([state,summary])=>{
      const form=document.querySelector('dialog form');
      form.querySelector('select').value=state;
      form.querySelector('textarea').value=summary;
    },[state,summary]);
    await g.click('确认分享给参与者');
    await g.wait(summary);
  }
  await contribute(reviewer,'ready','CHG-101、CHG-102 均要求验证。');
  const analyst=await seat(app,page,'企业 · 分析员');
  await openReport(analyst,title);
  await contribute(analyst,'blocked','手工对照发现 CHG-102 缺少测试记录。');
  await contribute(analyst,'ready','补证后手工对照，CHG-101 和 CHG-102 均通过。');
  reviewer=await seat(app,page,'企业 · 复核人');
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
  const launch=(args=[])=>_electron.launch({executablePath:path.join(bundle,'Contents/MacOS/CIOS'),
    args:['--cios-profile='+home,...args],timeout:90000});
  try {
    app=await launch(['--cios-wheel='+path.resolve(wheel)]);
    let page=await panel(app);
    await plugins(page,home);
    let reviewer=await seat(app,page,'企业 · 复核人');
    await reviewer.wait('登录你的空间');
    await openModelSettings(app);
    await page.getByRole('region',{name:'基座默认模型'}).waitFor();
    assert.match(await reviewer.text(),/登录你的空间/);
    await page.keyboard.press('Escape');
    await login(reviewer,state,'reviewer');
    if(process.argv.includes('--scheduler-only')) {
      await registerReleaseRole(reviewer,'changes');
      const analyst=await seat(app,page,'企业 · 分析员');
      await login(analyst,state,'analyst');
      await registerReleaseRole(analyst,'tests');
      const scheduled=await exerciseScheduler(app,page,receipt);
      await stop(app);app=null;
      app=await launch();page=await panel(app);
      reviewer=await seat(app,page,'企业 · 复核人');
      await login(reviewer,state,'reviewer');
      await openReport(reviewer,scheduled.goal);
      assert.equal(await receipt(reviewer),scheduled.version);
      console.log('独立配置重启后已回读相同总回执。');
      return;
    }
    await checkWorkbenchAppearance(app,page,reviewer);
    await reviewer.click('我的能力');
    await reviewer.wait('获准使用的组件');
    assert.doesNotMatch(await reviewer.text(),/使用此离线模型|使用 DSH 默认模型/);
    await reviewer.click('工作台首页');
    const diagnosis='请从这份手机钥匙连接记录里找出超时线索，交给我复核。';
    await nativeGoal(page,reviewer,diagnosis,'正在等待本次日志授权或验证结果');
    reviewer=await seat(app,page,'企业 · 复核人');
    await openReport(reviewer,diagnosis);
    await reviewer.wait('三个 Agent 的处理记录');
    assert.match(await reviewer.text(),/synthetic-analyst · Digital Key 0.5.0/);
    const hash=await reviewer.run(()=>location.hash);
    const analyst=await seat(app,page,'企业 · 分析员');
    await login(analyst,state,'analyst');
    await analyst.wait('选择日志并授权诊断');
    await analyst.click('去处理');
    await analyst.click('选择日志并授权');
    await prepareInput(analyst,fs.readFileSync(path.join(__dirname,'../components/digital-key/example.jsonl'),'utf8').trimEnd());
    await analyst.click('同意分析并交付摘要');
    await analyst.wait('诊断摘要已交给 synthetic-reviewer 复核');
    await seat(app,page,'企业 · 复核人');
    await reviewer.click('刷新报告');
    await reviewer.wait('已独立核对日志摘要');
    const report=await reviewer.text();
    assert.match(report,/DKRA-IOS-001（L1）/);
    assert.match(report,/事件数 2 · 会话数 1/);
    assert.doesNotMatch(report,/synthetic-session|connect_timeout/);
    await reviewer.click('验收这份报告');
    await reviewer.click('确认验收');
    const version=await receipt(reviewer);
    await seat(app,page,'企业 · 分析员');
    assert.equal(await receipt(analyst),version);
    await releaseCheck(app,page,'核对本次合成发布的变更和测试结果，告诉我哪项缺验证。');
    await exerciseAgentPlugin(app,page,receipt);
    const scheduled=await exerciseScheduler(app,page,receipt);
    if (process.argv.includes('--compare-manual')) await manualReleaseBaseline(app,page);
    let family=await seat(app,page,'家庭 · 成员一');
    await login(family,state,'alice');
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
    family=await seat(app,page,'家庭 · 成员一');
    if(imported) {
      await openReport(family,goal);
      await family.wait(imported);
      await chooseOfflineModel(app,page,bundled);
    }
    await authorize(family,goal,notes[0]);
    assert.doesNotMatch(await family.text(),/复核我的结果|DKRA-IOS-001|synthetic-analyst/);
    const bob=await seat(app,page,'家庭 · 成员二');
    await login(bob,state,'bob');
    await bob.wait('授权我的分工');
    await authorize(bob,goal,notes[1]);
    await shareDraft(bob);
    await seat(app,page,'家庭 · 成员一');
    await shareDraft(family);
    await family.click('刷新报告');
    await family.click('验收这份报告');
    await family.click('确认验收');
    await family.wait('已验收 · synthetic-alice');
    const familyVersion=await receipt(family,'alice');
    await seat(app,page,'家庭 · 成员二');
    assert.equal(await receipt(bob,'alice'),familyVersion);
    reviewer=await seat(app,page,'企业 · 复核人');
    const origins=[await family.run(()=>location.origin),await reviewer.run(()=>location.origin)];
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
    assert.equal(await page.getByRole('navigation',{name:'成员工作台'}).count(),0);
    await chooseOfflineModel(app,page,bundled);
    assert.equal(await page.getByRole('navigation',{name:'成员工作台'}).count(),0);
    await verifyBaseConversation(page);
    console.log('工作台已停用，基座设置保存默认模型，普通原生对话使用离线模型答出 12。');
    assert.equal(await page.evaluate(async()=>{
      const r=await fetch('/cios/domains/status');
      return r.ok && (r.headers.get('content-type') || '').includes('application/json') && 'family' in await r.json();
    }),false);
    await switchBundle(app,home,'cios-workbench',true);
    assert.equal(countWorkbench(),1);
    await stop(app);app=null;
    app=await launch();page=await panel(app);
    await plugins(page,home,true);
    const restored=await seat(app,page,'企业 · 复核人');
    await login(restored,state,'reviewer');
    await openReport(restored,diagnosis);
    assert.equal(await receipt(restored),version);
    assert.equal(await restored.run(()=>location.hash),hash);
    await openReport(restored,scheduled.goal);
    assert.equal(await receipt(restored),scheduled.version);
    const restoredFamily=await seat(app,page,'家庭 · 成员一');
    await login(restoredFamily,state,'alice');
    await openReport(restoredFamily,goal);
    await restoredFamily.wait('已验收 · synthetic-alice');
    assert.equal(await receipt(restoredFamily,'alice'),familyVersion);
    await restoredFamily.click('工作台首页');
    await restoredFamily.wait('选择参与成员');
    await restoredFamily.run(()=>{document.querySelector('.desk-composer input').value='请两位家人分别核对下周采购清单并汇总。';});
    await restoredFamily.click('选择参与成员');
    await restoredFamily.wait('用自然语言规划目标');
    await restoredFamily.run(()=>document.querySelector('dialog input[type=checkbox]').click());
    await restoredFamily.click('生成分工草案');
    await restoredFamily.wait('核对分工草案');
    if(imported) await restoredFamily.wait(bundled);
    assert.doesNotMatch(await restoredFamily.text(),/DKRA-IOS-001|synthetic-analyst/);
    await seat(app,page,'企业 · 复核人');
    await restored.click('工作台首页');
    await restored.wait('分发协作目标');
    await restored.run(()=>{document.querySelector('.desk-composer input').value='请核对手机钥匙连接日志中的超时记录。';});
    await restored.click('分发协作目标');
    await restored.wait('三个 Agent 的处理记录');
    assert.match(await restored.text(),/synthetic-analyst · Digital Key 0.5.0/);
    await openReport(restored,diagnosis);
    await reportProgress(page,restored,'签收了吗？','当前签收版本 '+version.split(' ')[1]);
    const signedFamily=await seat(app,page,'家庭 · 成员一');
    await openReport(signedFamily,goal);
    await reportProgress(page,signedFamily,'签收了吗？','当前签收版本 '+familyVersion.split(' ')[1]);
    const withdrawing=await seat(app,page,'家庭 · 成员二');
    await login(withdrawing,state,'bob');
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
    console.log('通过：原对话跟进、两域已签回执逐字核对，家庭席位撤回后回执即时失效。');
    console.log('通过：原生聊天输入、家庭双人模型拆解和执行、企业 Digital Key 分发和独立验证、四席位授权、两个签收版本重启回读、工作台插件停用与恢复。');
  } finally {
    if(app)await stop(app);
    fs.rmSync(home,{recursive:true,force:true});
  }
}
if(require.main===module)main().catch(err=>{console.error(err);process.exitCode=1;});
module.exports={until,switchBundle,desktopWindow,panel,seat,stop,login,nativeGoal,openReport,reportProgress,releaseCheck,importOfflineModel,openModelSettings,chooseOfflineModel,verifyBaseConversation};
