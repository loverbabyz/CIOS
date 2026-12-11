const assert = require('node:assert/strict');
const path = require('node:path');
const packagePath = path.resolve(__dirname, '../components/agents/project-review/manifest.json');
const manifest = require(packagePath);
const goal = '请核对两个项目的进展，列出阻塞和待决策事项。';
const records = [
  '合成项目青禾，12月11日。QH-04 已完成接口联调，下一轮测试日期待确认。',
  '合成项目山岚，12月11日。SL-09 等待测试样件，负责人需要决定是否调整排期。',
];

const desk = page => page.locator('[data-cios-surface]');
const button = (scope, name) => scope.getByRole('button', {name, exact: true});

async function openReport(page) {
  const view = desk(page);
  await button(view, '协作目标').click();
  await button(view.locator('.row').filter({hasText: goal}), '查看报告').click();
  await view.getByText(manifest.name, {exact: true}).waitFor();
}

async function authorize(page, record) {
  const view = desk(page);
  await openReport(page);
  await button(view, '授权我的 Agent').click();
  await button(view, '新增本次资料').click();
  await view.locator('dialog textarea').fill(record);
  await button(view, '保存到我的空间').click();
  await view.locator('dialog pre').filter({hasText: record}).waitFor();
  await button(view, '确认授权本次任务').click();
  await view.locator('dialog[open]').waitFor({state: 'hidden'});
}

async function review(page, record) {
  const view = desk(page);
  const ready = button(view, '复核我的结果');
  await ready.or(button(view, '重试我的分工')).waitFor({timeout: 240000});
  assert.ok(await ready.isVisible(), '本机模型未完成复核，分工已暂停');
  await ready.click();
  const dialog = view.locator('dialog');
  const draft = await dialog.getByLabel('要分享的结论').inputValue();
  assert.ok(draft.includes(record.match(/(?:QH|SL)-\d+/)[0]), '模型草稿须保留可核对的记录编号');
  await button(dialog, '查看我的授权原文').click();
  assert.equal(await dialog.locator('pre').filter({hasText: record}).textContent(), record);
  await dialog.getByLabel('本人复核').selectOption('ready');
  await button(dialog, '确认分享本次结果').click();
  await view.locator('dialog[open]').waitFor({state: 'hidden'});
  return draft;
}

exports.verify = async ({launch, login, switchAccount, quit, api}) => {
  launch();
  let page = await login('reviewer');
  let view = desk(page);
  await button(view, 'Agent 插件').click();
  const diagnostic = view.locator('.row').filter({hasText: 'digital-key-diagnosis'});
  await button(diagnostic, '停用').click();
  await button(diagnostic, '启用').waitFor();
  await button(view, '从文件安装').click();
  await view.locator('dialog input[type=file]').setInputFiles(packagePath);
  await button(view, '查看清单').click();
  await button(view, '确认安装').click();
  const installed = view.locator('.row').filter({hasText: manifest.id});
  await button(installed, '启用').click();
  await button(installed, '停用').waitFor();
  await button(view, '工作台首页').click();
  await button(view, '打开原生协作对话').click();
  const composer = page.locator('[data-composer-input][contenteditable=true]:visible');
  await composer.fill(goal);
  await composer.press('Enter');
  await page.getByText('已分发至 2 位成员的工作台。', {exact: false}).first().waitFor({timeout: 140000});
  const [group] = (await api(page, '/api/groups')).data.groups;
  const collection = '/api/groups/' + group.id + '/missions';
  const [mission] = (await api(page, collection)).data.missions;
  const resource = collection + '/' + mission.id;
  const assigned = (await api(page, resource)).data;
  assert.equal(assigned.agentPlugin.id, manifest.id);
  assert.equal(assigned.title, goal);
  assert.deepEqual(assigned.participants.map(p => p.task).sort(), manifest.steps.map(s => s.task).sort());
  assert.ok(assigned.participants.every(p => p.phase === 'pending'));

  // Return from the native conversation to the CIOS workspace.
  await switchAccount(page);
  page = await login('reviewer');
  await authorize(page, records[0]);
  await switchAccount(page);
  page = await login('analyst');
  await authorize(page, records[1]);
  const second = await review(page, records[1]);
  await switchAccount(page);
  page = await login('reviewer');
  await openReport(page);
  const first = await review(page, records[0]);
  view = desk(page);
  await button(view, '验收这份报告').click();
  await button(view, '确认验收').click();
  await view.getByText('已验收 · synthetic-reviewer', {exact: true}).waitFor();
  const signed = (await api(page, resource)).data;
  assert.equal(signed.receipt.version, signed.reportVersion);
  assert.deepEqual(signed.participants.map(p => p.summary).sort(), [first, second].sort());
  await quit();
  launch();
  page = await login('analyst');
  await openReport(page);
  assert.equal((await api(page, resource)).data.receipt.version, signed.receipt.version);
  await quit();
  console.log('双项目进展核对通过：Digital Key 诊断停用，清单导入，原生对话分工，双账号授权，本机生成私人草稿，成员核对来源后分享，发起人签收，重启回读同版回执。');
};
