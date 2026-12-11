// Check both plugin lifecycles on the signed desktop, using an isolated enterprise fixture.
const assert = require('node:assert/strict');
const {execFileSync} = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {_electron} = require('playwright-core');
const {until, switchBundle, stop} = require('./acceptance.cjs');

async function main() {
  const bundle = path.resolve(process.argv[2]);
  const wheel = path.resolve(process.argv[3]);
  const resources = path.join(bundle, 'Contents/Resources');
  const python = path.join(resources, 'python/bin/python3.12');
  const engine = path.join(resources, 'engine');
  const plugins = path.join(resources, 'default-plugins/node_modules');
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'cios-optional-diagnosis-'));
  const state = path.join(home, 'workspace');
  let app;
  async function enter(role) {
    const authority = (action, payload) => JSON.parse(execFileSync(python, ['-I', '-B',
      path.join(plugins, 'cios-accounts/authority.py'), engine, state, 'enterprise', action],
      {input: JSON.stringify(payload), encoding: 'utf8'}));
    const username = 'synthetic-' + role;
    const password = fs.readFileSync(path.join(state, 'enterprise/config', role + '.password'), 'utf8').trim();
    const member = authority('login', {username, password});
    assert.ok(member.ok);
    const handoff = authority('handoff', {key: member.key});
    assert.ok(handoff.ok);
    app = await _electron.launch({executablePath: path.join(bundle, 'Contents/MacOS/CIOS'),
      args: ['--cios-profile=' + home, '--cios-ticket=enterprise.' + handoff.ticket]});
    const page = await until(() => app.windows().find(p => p.url().startsWith('dsh-app:')), '打开成员桌面', 65000);
    const surface = page.locator('[data-cios-surface][data-user="' + username + '"]');
    await surface.waitFor({timeout: 65000});
    return surface;
  }
  const button = (parent, name) => parent.getByRole('button', {name, exact: true});
  try {
    execFileSync(python, ['-I', '-B', path.join(engine, 'desktop/host.py'), 'init', 'enterprise', state, '--wheel', wheel]);
    let surface = await enter('reviewer');
    for (const enabled of [false, true]) {
      await button(surface, 'Agent 插件').click();
      const agent = surface.locator('.row').filter({hasText: 'digital-key-diagnosis'});
      await button(agent, enabled ? '启用' : '停用').click();
      await button(agent, enabled ? '停用' : '启用').waitFor();
      await button(surface, '协作目标').click();
      await button(surface, '查询诊断经验').waitFor();
      assert.equal(await button(surface, '三个 Agent 协作诊断').count(), enabled ? 1 : 0);
    }
    await stop(app); app = undefined;
    surface = await enter('analyst');
    const name = 'P1-插件恢复合成样例.log';
    await button(surface, '进入日志诊断').click();
    await surface.locator('input[type=file]').setInputFiles({name, mimeType: 'text/plain',
      buffer: fs.readFileSync(path.join(__dirname, '../components/digital-key/synthetic-bluetoothkit.log.txt'))});
    await button(surface, '开始分析').click();
    const modal = surface.locator('dialog[open]');
    await modal.frameLocator('iframe').getByRole('heading', {name: '数字钥匙 BLE 诊断报告'}).waitFor({timeout: 70000});
    await button(modal, '关闭').click();
    const memberHome = await app.evaluate(() => process.env.DSH_HOME);
    assert.ok(memberHome && path.resolve(memberHome).startsWith(path.join(home, 'members') + path.sep));
    await switchBundle(app, memberHome, 'cios-file-diagnosis', false);
    await stop(app); app = undefined;
    surface = await enter('analyst');
    await button(surface, '协作目标').waitFor();
    assert.equal(await button(surface, '日志诊断').count(), 0);
    assert.equal(await button(surface, '进入日志诊断').count(), 0);
    await switchBundle(app, memberHome, 'cios-file-diagnosis', true);
    await stop(app); app = undefined;
    surface = await enter('analyst');
    await button(surface, '进入日志诊断').click();
    await surface.getByText(name, {exact: true}).waitFor();
    console.log('空间诊断 Agent 停启、DSH 恢复助手停启文件诊断插件、重启回读原报告通过。');
  } finally {
    if (app) await stop(app);
    fs.rmSync(home, {recursive: true, force: true});
  }
}

main().catch(error => { console.error(error.message.replace(/--cios-ticket=\S+/g, '[handoff]')); process.exitCode = 1; });
