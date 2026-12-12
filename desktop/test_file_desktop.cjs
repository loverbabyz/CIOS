const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

async function selectPair(page, baseline, retest) {
  const surface = page.locator('[data-cios-surface]');
  const panel = surface.locator('details').filter({has:page.locator('summary', {hasText:'对照两份报告'})});
  if (!await panel.evaluate(el=>el.open)) await panel.locator('summary').click();
  for (const [label,name] of [['基线报告',baseline],['复测报告',retest]]) {
    const select=panel.getByRole('combobox',{name:new RegExp('^'+label)});
    const value=await select.evaluate((el,name)=>[...el.options].find(o=>o.text.startsWith(name+' · '))?.value,name);
    assert.ok(value,'缺少指定测试报告 '+name);
    await select.selectOption(value);
  }
  return panel;
}

exports.verifyComparison = async function (page, baseline, retest, line) {
  const same = await selectPair(page,baseline,baseline);
  await same.getByText('请选择两份不同的报告。').waitFor();
  assert.equal(await same.getByRole('table').count(),0);
  const panel = await selectPair(page,baseline,retest);
  const table = panel.getByRole('table',{name:'诊断证据对照'});
  const cells = label=>table.getByRole('row').filter({has:page.getByRole('rowheader',{name:label,exact:true})}).getByRole('cell').allTextContents();
  assert.deepEqual(await cells('日志文件'),[baseline,retest]);
  assert.deepEqual(await cells('识别事件数'),['2','1']);
  assert.deepEqual(await cells('首次异常'),['连接池计时器超时','未定位到可引用异常']);
  assert.deepEqual(await cells('判断依据'),['BKConnectionPool.BKError.timeoutElapsed','—']);
  assert.deepEqual(await cells('原始位置与时间'),['L'+line+' · 2026-12-11 10:00:10.000','—']);
  assert.deepEqual(await cells('DKRA-IOS-001'),['命中','未命中']);
  for (const [side,name] of [['基线',baseline],['复测',retest]]) {
    await panel.getByRole('button',{name:'打开'+side+'原报告'}).click();
    const dialog = page.locator('[data-cios-surface] dialog[open]');
    assert.equal(await dialog.locator('iframe').getAttribute('title'),name+' 诊断报告');
    await dialog.frameLocator('iframe').getByRole('heading',{name:'数字钥匙 BLE 诊断报告'}).waitFor();
    await dialog.getByRole('button',{name:'关闭'}).click();
  }
};

exports.verify = async function ({home, launch, login, desktopAs, attach, switchAccount, quit}) {
  const surface = page => page.locator('[data-cios-surface]');
  const button = (page, name) => surface(page).getByRole('button', {name, exact:true});
  launch();
  let page = await login('analyst',true,true);
  await button(page, '进入日志诊断').click();
  const file = surface(page).getByLabel('拖入一个日志文件，或点击选择');
  await file.setInputFiles({name:'unknown.log', mimeType:'text/plain', buffer:Buffer.from('unrelated synthetic text')});
  await button(page, '开始分析').click();
  await surface(page).getByText(/未识别支持的数字钥匙 SDK 记录/).waitFor();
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
  await surface(page).getByText('对照两份报告').click();
  await surface(page).getByText('再分析一份日志，即可选择基线和复测报告。').waitFor();
  const retestName = 'synthetic-retest-start-only.jsonl';
  const retestBytes = fs.readFileSync(path.resolve(__dirname,'../components/digital-key/retest.jsonl'));
  const copyName = 'synthetic-retest-copy.jsonl';
  for (const filename of [retestName,copyName]) {
    await file.setInputFiles({name:filename,mimeType:'application/x-ndjson',buffer:retestBytes});
    await button(page,'开始分析').click();
    await modal.frameLocator('iframe').getByRole('heading',{name:'数字钥匙 BLE 诊断报告'}).waitFor({timeout:70000});
    await modal.getByRole('button',{name:'关闭'}).click();
  }
  await exports.verifyComparison(page,name,retestName,465002);
  const duplicate = await selectPair(page,retestName,copyName);
  await duplicate.getByText(/两份报告的 SHA-256 相同/).waitFor();
  for (const [platform, record, evidence] of [
    ['Android', '2030-04-01 09:00:00.123 E ICSICCECarKeyImpl: [ICSICCECarKeyImpl] key sync fail can not find key', '同步时找不到钥匙'],
    ['HarmonyOS', '42: 2030/04/01 09:00:00:123 [I]: [ [DK] RpaClient ] onParkStop, errorOptions: [{"errorCode":10046,"errorMsg":"挡位被干预，请上车接管！"}]', 'code=10046']
  ]) {
    await file.setInputFiles({name:platform+'.txt',mimeType:'text/plain',buffer:Buffer.from('synthetic header\n'+record)});
    await button(page,'开始分析').click();
    await report.getByRole('heading',{name:'数字钥匙 SDK 诊断报告'}).waitFor({timeout:70000});
    const content=await report.locator('main').innerText();
    assert.ok(content.includes(platform) && content.includes(evidence) && content.includes('L2'));
    await modal.getByRole('button',{name:'关闭'}).click();
  }
  // A previously unknown SDK module becomes analyzable by saving a standard flow.
  await surface(page).getByText('业务场景管理',{exact:true}).click();
  await button(page,'新增业务场景').click();
  const editor=surface(page).locator('dialog[open]');
  await editor.getByLabel('场景名称').fill('合成资料接收');
  await editor.getByLabel('SDK 平台').selectOption('Android');
  await editor.getByLabel('日志模块').fill('SyntheticTransfer');
  await editor.getByLabel('标准流程（步骤名称 | 调用点）').fill('接收开始 | onBegin\n接收结束 | onEnd');
  await editor.getByLabel('定位根因还需要的证据').fill('请提供对端接收回执。');
  await editor.getByRole('button',{name:'保存标准流程'}).click();
  await surface(page).getByText('已保存场景流程。新报告将使用该版本。').waitFor();
  const sceneNames=['synthetic-before.txt','synthetic-after.txt'];
  const stamp='2030-01-01 10:00:00.100 I SyntheticTransfer: ';
  for (let i=0;i<2;i++) {
    const lines=i?[stamp+'onBegin',stamp+'onEnd']:['synthetic prefix',stamp+'onBegin'];
    await file.setInputFiles({name:sceneNames[i],mimeType:'text/plain',buffer:Buffer.from(lines.join('\n'))});
    await button(page,'开始分析').click();
    await report.getByRole('heading',{name:'标准流程与实际回放'}).waitFor({timeout:70000});
    assert.ok((await report.locator('main').innerText()).includes('合成资料接收'));
    await modal.getByRole('button',{name:'关闭'}).click();
  }
  const scenePair=await selectPair(page,...sceneNames);
  const stepRow=scenePair.getByRole('row').filter({has:page.getByRole('rowheader',{name:'onEnd',exact:true})});
  assert.deepEqual(await stepRow.getByRole('cell').allTextContents(),['0','1']);
  await surface(page).getByText('业务场景管理',{exact:true}).click();
  await button(page,'从正常日志新建场景').click();
  await editor.getByLabel('场景名称').fill('合成批次检查');
  const dataFile = (name,text) => ({name,mimeType:'text/plain',buffer:Buffer.from(text)});
  const audit = '2030-01-01 11:00:00.100 I SyntheticAudit: ';
  await editor.getByLabel('正常样本日志').setInputFiles(dataFile('normal.txt',audit+'onBegin\n'+audit+'onEnd'));
  await editor.getByLabel('样本来源').selectOption('synthetic');
  await editor.getByLabel('参考源码版本或提交').fill('synthetic-v1');
  await editor.getByLabel('对应 SDK 源码与错误码文件').setInputFiles(dataFile('Audit.kt',
    ['onBegin','onEnd','onAbort'].map(event=>'Log.i(TAG,"'+event+'")').join('\n')));
  await editor.getByRole('button',{name:'提取候选步骤'}).click();
  await editor.getByRole('button',{name:'稍后核对'}).click({timeout:90000});
  const attemptsFile=dataFile('synthetic-attempts.txt',
    ['onBegin','onEnd','onBegin','onAbort code:71'].map(v=>audit+v).join('\n'));
  await surface(page).getByLabel('回放流程').selectOption({index:1});
  await file.setInputFiles(attemptsFile);
  await button(page,'开始分析').click();
  await report.getByRole('heading',{name:'按次回放'}).waitFor({timeout:75000});
  await modal.getByRole('button',{name:'关闭'}).click();
  await surface(page).getByText('业务场景管理',{exact:true}).click();
  await button(page,'核对 Agent 草案').click();
  await editor.getByText(/仅源码中发现的分支/).waitFor();
  await editor.getByRole('button',{name:'补充正常日志'}).click();
  await editor.getByLabel('补充的正常日志').setInputFiles(dataFile('normal-independent.txt','independent fixture\n'+audit+'onBegin\n'+audit+'onEnd'));
  await editor.getByLabel('补充样本来源').selectOption('synthetic');
  await editor.getByLabel('样本对应的 SDK 版本').fill('synthetic-v1');
  await editor.getByLabel('版本核实依据').fill('独立验收输入与 Fixture 版本清单一致');
  await editor.getByRole('button',{name:'核对样本与源码'}).click();
  await editor.getByText(/完整正常路径已核对/).waitFor();
  await editor.getByText(/已验证 · 补充样本 L2/).waitFor();
  await editor.getByText(/缺少补充日志证据/).waitFor();
  await editor.getByRole('button',{name:'确认并保存标准流程'}).click();
  await surface(page).getByText(/已保存标准流程，新报告/).waitFor();
  await surface(page).getByLabel('对比前次诊断（选填）').selectOption({index:1});
  await file.setInputFiles(attemptsFile);
  await button(page,'开始分析').click();
  await report.getByRole('heading',{name:'按次回放'}).waitFor({timeout:75000});
  const timelines=report.getByRole('list',{name:'逐节点回放时间线'});
  assert.equal(await timelines.count(),2);
  assert.equal(await report.locator('.cios-replay-legend').count(),2);
  const stopped=timelines.nth(1);
  assert.deepEqual(await stopped.locator('code').allTextContents(),
    ['L3 · 2030-01-01 11:00:00.100','L4 · 2030-01-01 11:00:00.100']);
  assert.equal(await stopped.locator('.am-tl-item--hi .am-tl-title').textContent(),'首次偏差 · 提前停止');
  assert.equal(await stopped.locator('li').last().locator('.am-tl-text').textContent(),'未见此回调');
  const drill=stopped.locator('details.node-evidence');
  await drill.locator('summary').click();
  assert.equal(await drill.locator('.cited-line samp').textContent(),audit+'onAbort code:71');
  assert.equal(await drill.locator('pre').filter({hasText:'Audit.kt:L3'}).locator('samp').textContent(),'Log.i(TAG,"onAbort")');
  assert.ok(await drill.getByText(/71 · 对应版本缺少唯一码义/).isVisible());
  await drill.locator('summary').press('Enter');
  assert.equal(await drill.getAttribute('open'),null);
  const conclusions=report.locator('table').filter({has:report.getByRole('columnheader',{name:'前次结论'})});
  assert.equal(await conclusions.getByRole('cell',{name:'一致',exact:true}).count(),2);
  const runs=await report.locator('main').innerText();
  for (const value of ['已确认的标准流程','第 1 段 · L1–L2','第 2 段 · L3–L4','code=71']) assert.ok(runs.includes(value),value);
  await modal.getByRole('button',{name:'关闭'}).click();
  await switchAccount(page);
  page = await login('reviewer');
  assert.equal(fs.existsSync(path.join(home,'remembered-session')),false);
  await button(page,'打开原生协作对话').waitFor();
  assert.equal(await button(page,'日志诊断').count(),0);
  assert.equal(await surface(page).getByText(name,{exact:true}).count(),0);
  assert.equal(await surface(page).getByText('对照两份报告').count(),0);
  // Recreate the 0.7.0 summary format in the disposable copy, keeping both source HTML reports intact.
  const reportRoot = path.join(home,'workspace/enterprise/file-reports');
  const copy = fs.readdirSync(reportRoot).flatMap(space=>fs.readdirSync(path.join(reportRoot,space))
    .map(id=>path.join(reportRoot,space,id,'summary.json'))).filter(f=>fs.existsSync(f))
    .find(f=>JSON.parse(fs.readFileSync(f,'utf8')).name===copyName);
  assert.ok(copy);
  const legacy = JSON.parse(fs.readFileSync(copy,'utf8'));
  delete legacy.first;
  fs.writeFileSync(copy,JSON.stringify(legacy));
  await quit();launch();
  page = await login('analyst',false,true);
  await quit();launch();page=await desktopAs('analyst');
  await button(page,'日志诊断').click();
  await exports.verifyComparison(page,name,retestName,465002);
  const historical = await selectPair(page,name,copyName);
  await historical.getByRole('cell',{name:'旧报告未记录此项',exact:true}).waitFor();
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
  await button(page,'打开原生协作对话').waitFor();
  assert.equal(await button(page,'日志诊断').count(),0);
  assert.equal(await surface(page).getByText(name,{exact:true}).count(),0);
  await quit();
  console.log('文件拖放、HTML 导出、两轮证据与规则对照、同源提示、两份原报告回读、重启与双账号隔离通过。');
};
