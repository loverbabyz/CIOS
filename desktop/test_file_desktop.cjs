const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

exports.verify = async function ({home, launch, login, desktopAs, attach, switchAccount, quit}) {
  const surface = page => page.locator('[data-cios-surface]');
  const button = (page, name) => surface(page).getByRole('button', {name, exact:true});
  launch();
  let page = await login('analyst',true,true);
  await button(page, '进入日志诊断').click();
  const file = surface(page).locator('input[type=file]');
  await file.setInputFiles({name:'unknown.log', mimeType:'text/plain', buffer:Buffer.from('unrelated synthetic text')});
  await button(page, '开始分析').click();
  await surface(page).getByText(/没有匹配到数字钥匙/).waitFor();
  const name = 'synthetic-8MiB-BluetoothKit.log';
  const sample = path.resolve(__dirname, '../components/digital-key/synthetic-bluetoothkit.log.txt');
  fs.writeFileSync(path.join(home,name),'synthetic context\n'.repeat(465000) + fs.readFileSync(sample, 'utf8'));
  const drop = surface(page).locator('.log-drop');
  await drop.scrollIntoViewIfNeeded();
  const bounds = await drop.boundingBox();
  const client = await page.context().newCDPSession(page);
  async function dropFiles(files) {
    const data = {items:[], files, dragOperationsMask:1};
    for (const type of ['dragEnter','dragOver','drop']) {
      await client.send('Input.dispatchDragEvent',{type,x:bounds.x+10,y:bounds.y+10,data});
    }
  }
  await dropFiles([sample,path.join(home,name)]);
  await surface(page).getByText('请一次拖入一个日志文件。').waitFor();
  assert.equal(await file.evaluate(input=>input.files.length),0);
  for (const [invalidName,bytes,message] of [
    ['unsupported.png',10,'请选择 .log、.txt、.jsonl 或 .ndjson 日志文件。'],
    ['empty.log',0,'请选择非空、16 MiB 以内的日志文件。'],
    ['oversize.log',16*1024*1024+1,'请选择非空、16 MiB 以内的日志文件。']
  ]) {
    const invalidPath=path.join(home,invalidName);
    fs.writeFileSync(invalidPath,'');
    fs.truncateSync(invalidPath,bytes);
    await dropFiles([invalidPath]);
    await surface(page).getByText(message,{exact:true}).waitFor();
    assert.equal(await file.evaluate(input=>input.files.length),0);
  }
  await dropFiles([path.join(home,name)]);
  assert.equal(await file.evaluate(input=>input.files[0].name),name);
  await client.detach();
  await button(page,'开始分析').click();
  const modal = surface(page).locator('dialog[open]');
  const report = modal.frameLocator('iframe');
  await report.getByText('Digital Key 规则与观测分组明细', {exact:true}).click({timeout:70000});
  await report.locator('details[id^=group] summary').first().click({timeout:70000});
  const initial = await modal.boundingBox();
  await modal.getByRole('button',{name:'最大化'}).click();
  assert.ok((await modal.boundingBox()).height > initial.height);
  await modal.getByLabel('缩放').selectOption('150');
  await report.locator('html').evaluate(el=>getComputedStyle(el).zoom);
  await report.getByText('Digital Key 规则与观测分组明细', {exact:true}).click();
  assert.equal(await report.locator('html').evaluate(el=>getComputedStyle(el).zoom), '1.5');
  await report.locator('details[id^=group] summary').first().click();
  await modal.getByRole('button',{name:'还原大小'}).click();
  await report.getByText(/DKRA-IOS-001/).first().waitFor();
  assert.equal(await modal.locator('iframe').getAttribute('sandbox'),'');
  await modal.getByLabel('缩放').selectOption('100');
  const link = modal.getByRole('link',{name:'保存 HTML 文件'});
  const download = page.waitForEvent('download');
  await link.click();
  const exported = await download;
  assert.equal(exported.suggestedFilename(),name+'.html');
  const output = path.join(home,'result.html');
  await exported.saveAs(output);
  assert.equal(fs.readFileSync(output,'utf8'),await modal.locator('iframe').getAttribute('srcdoc'));
  assert.equal(await report.locator('a[href$=".json"],a[href$=".md"]').count(),0);
  await modal.getByRole('button',{name:'关闭'}).click();
  await switchAccount(page);
  page = await login('reviewer');
  assert.equal(fs.existsSync(path.join(home,'remembered-session')),false);
  await button(page,'日志诊断').click();
  await surface(page).getByText(/此账号没有 Digital Key/).waitFor();
  assert.equal(await surface(page).getByText(name,{exact:true}).count(),0);
  await quit();launch();
  page = await login('analyst',false,true);
  await quit();launch();page=await desktopAs('analyst');
  await button(page,'日志诊断').click();
  await surface(page).locator('.row').filter({hasText:name}).getByRole('button',{name:'查看 HTML 报告'}).click();
  await surface(page).frameLocator('iframe').getByRole('heading',{name:'数字钥匙 BLE 诊断报告'}).waitFor();
  await surface(page).locator('dialog[open]').getByRole('button',{name:'关闭'}).click();
  await button(page,'身份与权限').click();
  await page.getByRole('button',{name:'退出登录',exact:true}).click().catch(err=>{if(!page.isClosed())throw err;});
  const gate=await attach('file:');
  await gate.getByLabel('用户名').waitFor();
  assert.equal(await gate.getByLabel('密码').inputValue(),'');
  assert.equal(fs.existsSync(path.join(home,'remembered-session')),false);
  await quit();launch();page=await login('reviewer');
  await button(page,'日志诊断').click();
  assert.equal(await surface(page).getByText(name,{exact:true}).count(),0);
  await quit();
  console.log('文件选择和原生拖放、格式及多文件拒绝、HTML 导出、保持登录重启、退出重验及双账号隔离通过。');
};
