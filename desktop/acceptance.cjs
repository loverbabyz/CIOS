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
  await page.getByRole('navigation',{name:'成员工作台'}).waitFor({timeout:120000});
  assert.equal(await page.evaluate(()=>typeof window.dshDesktop?.browser?.acquire),'function');
  assert.ok(await app.evaluate(({Menu})=>Boolean(Menu.getApplicationMenu()?.getMenuItemById('cios-tools'))),
    'DSH 完成启动后应保留 CIOS 原生菜单');
  return page;
}
async function seat(app,page,label) {
  await page.getByRole('button',{name:label,exact:true}).click();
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
async function login(g,state,role) {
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
  await g.wait(sub==='config'?'家庭协作体验':'数字钥匙诊断体验');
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
async function switchWorkbench(app,home,enable) {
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
  await recovery.locator('a[href="dsh-recovery://preview-'+action+'?id=cios-workbench"]').click();
  const manifest=path.join(home,'profiles/cios/package.json');
  await until(()=>JSON.parse(fs.readFileSync(manifest)).dsh.profile.bundles.includes('cios-workbench')===enable,'插件选择未保存');
}
async function main() {
  if(!wheel)throw Error('需要提供 CIOS.app 和 Digital Key 0.5.0 wheel');
  const home=fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(),'cios-dsh-')));
  const state=path.join(home,'workspace');
  let app;
  const launch=(args=[])=>_electron.launch({executablePath:path.join(bundle,'Contents/MacOS/CIOS'),
    args:['--cios-profile='+home,...args],timeout:90000});
  try {
    app=await launch(['--cios-wheel='+path.resolve(wheel)]);
    let page=await panel(app);
    await plugins(page,home);
    const reviewer=await seat(app,page,'企业 · 复核人');
    await login(reviewer,state,'reviewer');
    assert.equal(await reviewer.run(()=>location.hash),'#desk');
    await reviewer.run(()=>{document.querySelector('.desk-composer input').value='请从这份手机钥匙连接记录里找出超时线索，交给我复核。';});
    await reviewer.click('提交诊断目标');
    await reviewer.wait('三个 Agent 的处理记录');
    assert.match(await reviewer.text(),/synthetic-analyst · Digital Key 0.5.0/);
    const hash=await reviewer.run(()=>location.hash);
    const analyst=await seat(app,page,'企业 · 分析员');
    await login(analyst,state,'analyst');
    await analyst.wait('选择日志并授权诊断');
    await analyst.click('去处理');
    await analyst.click('选择日志并授权');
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
    const receipt=async g=>{
      await g.click('刷新报告');
      await g.click('已验收 · synthetic-reviewer');
      await g.wait('报告版本 ');
      return (await g.text()).match(/报告版本 [0-9a-f]{64}/)[0];
    };
    const version=await receipt(reviewer);
    await seat(app,page,'企业 · 分析员');
    assert.equal(await receipt(analyst),version);
    const family=await seat(app,page,'家庭 · 成员一');
    await login(family,state,'alice');
    await family.run(()=>{document.querySelector('.desk-composer input').value='请两位家人分别核对下周采购清单并汇总。';});
    await family.click('选择参与成员');
    await family.wait('用自然语言规划目标');
    await family.run(()=>{document.querySelector('dialog input[type=checkbox]').click();});
    await family.click('生成分工草案');
    await family.wait('核对分工草案');
    assert.doesNotMatch(await family.text(),/DKRA-IOS-001|synthetic-analyst/);
    const bob=await seat(app,page,'家庭 · 成员二');
    await login(bob,state,'bob');
    const origins=[await family.run(()=>location.origin),await reviewer.run(()=>location.origin)];
    assert.notEqual(...origins);
    await switchWorkbench(app,home,false);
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
    assert.equal(await app.evaluate(({Menu})=>Boolean(Menu.getApplicationMenu()?.getMenuItemById('cios-tools'))),false);
    assert.equal(await page.evaluate(async()=>{
      const r=await fetch('/cios/domains/status');
      return r.ok && (r.headers.get('content-type') || '').includes('application/json') && 'family' in await r.json();
    }),false);
    await switchWorkbench(app,home,true);
    assert.equal(countWorkbench(),1);
    await stop(app);app=null;
    app=await launch();page=await panel(app);
    await plugins(page,home,true);
    const restored=await seat(app,page,'企业 · 复核人');
    await login(restored,state,'reviewer');
    await restored.click('协作目标');
    await restored.click('查看报告');
    assert.equal(await receipt(restored),version);
    assert.equal(await restored.run(()=>location.hash),hash);
    console.log('通过：桌面基座独立启动、插件重新启用、四席位隔离、家庭模型拆解、企业首页分发、待办授权、Digital Key 独立复算与签收版本回读。');
  } finally {
    if(app)await stop(app);
    fs.rmSync(home,{recursive:true,force:true});
  }
}
if(require.main===module)main().catch(err=>{console.error(err);process.exitCode=1;});
module.exports={panel,seat,stop};
