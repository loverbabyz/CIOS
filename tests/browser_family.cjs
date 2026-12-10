// Run against a temporary personal-domain instance, using three independent browser contexts.
const assert = require("node:assert/strict");
const {spawn, spawnSync} = require("node:child_process");
const {randomBytes} = require("node:crypto");
const {once} = require("node:events");
const fs = require("node:fs");
const net = require("node:net");
const os = require("node:os");
const path = require("node:path");
const {chromium} = require("playwright-core");

const project = path.resolve(__dirname, "..");
const python = process.env.CIOS_TEST_PYTHON || path.join(project, ".venv/bin/python");
const screenshots = process.env.CIOS_TEST_SCREENSHOTS;
const loginOnly = process.argv.includes("--login-only");
const state = fs.mkdtempSync(path.join(os.tmpdir(), "cios-web-"));
const env = {...process.env, CIOS_SECRET_KEY: randomBytes(40).toString("hex"),
  CIOS_TRUST_DOMAIN: "local", CIOS_STATE_DIR: state, PYTHONDONTWRITEBYTECODE: "1"};
const pass = randomBytes(24).toString("hex");
const manage = (args, input) => {
  const result = spawnSync(python, ["manage.py", ...args], {
    cwd: project, env, encoding: "utf8", input, detached: true, timeout: 30000});
  assert.equal(result.status, 0, result.stderr);
  return result.stdout.trim();
};
const btn = (page, name) => page.getByRole("button", {name, exact: true});
const click = (page, name) => btn(page, name).click();
async function submitLogin(page, name, password, expectedStatus) {
  await page.getByLabel("用户名").fill(name);
  await page.getByLabel("密码", {exact: true}).fill(password);
  const [response] = await Promise.all([
    page.waitForResponse(r => r.url().endsWith("/api/login") && r.request().method() === "POST"),
    click(page, "登录"),
  ]);
  const site = new URL(page.url()).origin;
  assert.equal(response.status(), expectedStatus);
  assert.equal(await response.request().headerValue("origin"), site);
  const referer = await response.request().headerValue("referer");
  assert.ok(referer && new URL(referer).origin === site, "Login must use its same-origin referrer policy");
}
async function login(page, name) {
  await submitLogin(page, name, pass, 200);
  await page.getByRole("heading", {name: "私人笔记"}).waitFor();
}
async function checkLoginRetry(page) {
  await submitLogin(page, "family-a", pass + "!", 401);
  await page.getByText("用户名或密码不正确。", {exact: true}).waitFor();
  await page.context().clearCookies({name: "cios_csrf"});
  await login(page, "family-a");
}
async function save(page, value) {
  await click(page, "＋ 写笔记");
  await page.getByLabel("笔记内容").fill(value);
  await click(page, "保存私人笔记");
  await page.locator(".note").filter({hasText: value.split("\n")[0]}).waitFor();
}
async function screenshot(page, name) {
  if (screenshots) await page.screenshot({path: path.join(screenshots, name + ".png")});
}
async function exerciseFamilyTasks(alice, bob, peer) {
  const title = "取周末的订书";
  const task = page => page.locator(".task-row").filter({has: page.getByText(title, {exact: true})});
  await login(peer, "family-c");
  await click(peer, "成员与邀请");
  const address = await peer.getByLabel("将地址交给邀请你的家庭创建者").inputValue();
  await click(alice, "成员与邀请");
  await click(alice, "邀请成员");
  await alice.getByLabel("对方的邀请地址").fill(address);
  await click(alice, "发送邀请");
  await alice.getByText(/邀请已处理/).waitFor();
  await click(peer, "成员与邀请");
  await click(peer, "接受邀请");
  await peer.getByRole("heading", {name: "周末家庭"}).waitFor();
  for (const page of [alice, bob, peer]) await click(page, "家庭任务");
  await click(alice, "新建任务");
  await alice.getByLabel("任务名称").fill(title);
  // Simulate losing only the acknowledgement after the server has saved the task.
  await alice.route("**/tasks", async route => {
    const saved = await route.fetch();
    assert.equal(saved.status(), 201);
    await route.abort("failed");
  }, {times: 1});
  await click(alice, "创建任务");
  await alice.locator("dialog").getByText(/未能连接本机服务/).waitFor();
  await click(alice, "创建任务");
  await task(alice).getByText("待分配", {exact: true}).waitFor();
  assert.equal(await task(alice).count(), 1);

  async function assignBob() {
    await click(task(alice), "分配");
    await alice.getByLabel("承办人").selectOption({label: "family-b"});
    await click(alice, "确认分配");
    await task(alice).getByText("待接手").waitFor();
    await click(bob, "刷新任务");
    await task(bob).getByText("待接手").waitFor();
  }
  await assignBob();
  await click(peer, "刷新任务");
  await peer.getByText("目前没有分配给你的任务。").waitFor();
  assert.equal(await peer.getByText(title, {exact: true}).count(), 0);
  assert.equal(await btn(peer, "新建任务").count(), 0);
  await click(task(bob), "接手");
  await task(bob).getByText("进行中").waitFor();
  // The owner's old revision must not undo a newer acceptance.
  await click(task(alice), "收回");
  await alice.getByText(/任务状态或成员权限已变化/).waitFor();
  await task(alice).getByText("进行中").waitFor();
  await click(task(bob), "交回");
  await bob.getByText("目前没有分配给你的任务。").waitFor();
  await click(alice, "刷新任务");
  await assignBob();
  await click(task(alice), "收回");
  await task(alice).getByText("待分配").waitFor();
  await click(bob, "刷新任务");
  await bob.getByText("目前没有分配给你的任务。").waitFor();
  await assignBob();
  await click(task(bob), "接手");
  await task(bob).getByText("进行中").waitFor();
  assert(await bob.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
  await screenshot(bob, "family-task-mobile");
  await click(task(bob), "标记完成");
  await task(bob).getByText("已完成").waitFor();
  await click(alice, "刷新任务");
  await click(task(alice), "归档");
  await click(alice, "确认归档");
  await alice.getByText("已归档（1）").click();
  await task(alice).getByText("已归档", {exact: true}).waitFor();
  await bob.reload();
  await bob.getByRole("heading", {name: "家庭任务"}).waitFor();
  await bob.getByText("目前没有分配给你的任务。").waitFor();
  assert.equal(await bob.getByText(title, {exact: true}).count(), 0);
  await click(bob, "退出");
  await bob.getByLabel("用户名").waitFor();
  await bob.getByLabel("用户名").fill("family-b");
  await bob.getByLabel("密码", {exact: true}).fill(pass);
  await click(bob, "登录");
  await bob.getByRole("heading", {name: "家庭任务"}).waitFor();
  await bob.getByText("目前没有分配给你的任务。").waitFor();
}
async function run() {
  let server, browser;
  try {
    manage(["migrate", "--noinput"]);
    for (const name of loginOnly ? ["family-a"] : ["family-a", "family-b", "family-c"])
      manage(["provision", name], pass + "\n" + pass + "\n");
    const reserve = net.createServer();
    reserve.listen(0, "127.0.0.1");
    await once(reserve, "listening");
    const port = reserve.address().port;
    await new Promise((resolve) => reserve.close(resolve));
    const origin = "http://127.0.0.1:" + port;
    async function startServer() {
      server = spawn(python, ["examples/family_web.py", "--port", String(port)],
        {cwd: project, env, stdio: "ignore"});
      for (let i = 0; i < 60; i++) {
        assert.equal(server.exitCode, null, "Test server exited");
        if (await fetch(origin).then(r => r.ok).catch(() => false)) return;
        await new Promise(r => setTimeout(r, 100));
      }
      throw Error("Test server did not become ready");
    }
    async function restartServer() {
      const stopped = once(server, "exit");
      server.kill();
      await stopped;
      await startServer();
    }
    await startServer();
    browser = await chromium.launch({executablePath: process.env.CIOS_TEST_BROWSER ||
      "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", chromiumSandbox: true});
    const alice = await browser.newPage({viewport: {width: 1280, height: 820}});
    if (loginOnly) {
      await alice.goto(origin);
      await checkLoginRetry(alice);
      console.log("PASS: native browser login, wrong password (401), renewed CSRF cookie, successful retry (200).");
      return;
    }
    const bob = await browser.newPage({viewport: {width: 960, height: 790}});
    const peer = await browser.newPage();
    const errors = [];
    for (const page of [alice, bob, peer]) {
      page.on("pageerror", error => errors.push(error.message));
      page.setDefaultTimeout(7000);
      await page.goto(origin);
    }
    await screenshot(alice, "login");
    await Promise.all([checkLoginRetry(alice), login(bob, "family-b")]);
    await save(alice, "野餐清单\n水、苹果和野餐垫。");
    await save(bob, "我的周末\n还书。");
    await alice.reload();
    await alice.getByText("野餐清单", {exact: true}).waitFor();
    assert.equal(await alice.getByText("我的周末", {exact: true}).count(), 0);
    assert.equal(await bob.getByText("野餐清单", {exact: true}).count(), 0);
    await screenshot(alice, "notes");
    await require("./browser_personal.cjs")(alice, bob);
    await click(alice, "私人笔记");
    await save(alice, "临时合成笔记");
    await alice.locator(".note").filter({hasText: "临时合成笔记"}).click();
    await click(alice, "存为记忆");
    await alice.getByText(/记忆 · 私人笔记 · 有效至/).waitFor();
    await click(alice, "私人笔记");
    await alice.locator(".note").filter({hasText: "临时合成笔记"}).click();
    await click(alice, "删除原笔记");
    await click(alice, "确认删除原笔记");
    await alice.getByText("原笔记已删除。").waitFor();
    await click(alice, "个人资料库");
    await alice.getByText("还没有保存知识或记忆。").waitFor();
    await click(bob, "成员与邀请");
    const address = await bob.getByLabel("将地址交给邀请你的家庭创建者").inputValue();
    await click(alice, "成员与邀请");
    await click(alice, "创建家庭");
    await alice.getByLabel("家庭名称").fill("周末家庭");
    await alice.locator("dialog").getByRole("button", {name: "创建家庭"}).click();
    await click(alice, "邀请成员");
    await alice.getByLabel("对方的邀请地址").fill(address);
    await click(alice, "发送邀请");
    await click(bob, "成员与邀请");
    await click(bob, "接受邀请");
    await bob.getByRole("heading", {name: "周末家庭"}).waitFor();
    assert.equal(await btn(bob, "邀请成员").count(), 0);
    await click(alice, "私人笔记");
    await alice.locator(".note").filter({hasText:"野餐清单"}).click();
    await click(alice, "分享这条笔记");
    await alice.getByLabel("接收人").selectOption({label: "family-b"});
    await click(alice, "确认只读分享");
    await click(bob, "家庭共享");
    await click(bob, "阅读");
    await bob.locator("dialog").getByText(/水、苹果和野餐垫/).waitFor();
    assert.equal(await bob.locator("dialog textarea").count(), 0);
    await click(bob, "存为记忆");
    await bob.getByText(/记忆 · 来自分享 · 有效至/).waitFor();
    await click(bob, "阅读原文");
    await bob.locator("dialog").getByText(/水、苹果和野餐垫/).waitFor();
    await click(bob, "关闭");
    await click(bob, "家庭共享");
    await btn(bob, "阅读").waitFor();
    await click(alice, "撤销分享");
    await click(alice, "确认撤销");
    await alice.getByText("你目前没有对外分享的笔记。").waitFor();
    // The receiver still has the old list rendered and opens it in the same session.
    await click(bob, "阅读");
    await bob.getByText("目前没有收到的分享。").waitFor();
    assert.equal(await bob.getByText(/水、苹果和野餐垫/).count(), 0);
    await click(bob, "个人资料库");
    await bob.getByText("还没有保存知识或记忆。").waitFor();
    await bob.getByLabel("搜索原文").fill("野餐");
    await click(bob, "搜索资料");
    await bob.getByText("没有匹配的条目。").waitFor();
    await bob.setViewportSize({width: 375, height: 760});
    await click(bob, "私人笔记");
    await bob.locator(".note").waitFor();
    assert(await bob.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
    await screenshot(bob, "mobile");
    await click(bob, "退出");
    await bob.getByLabel("用户名").waitFor();
    await bob.reload();
    assert.equal(await bob.getByText("我的周末", {exact: true}).count(), 0);
    await click(alice, "私人笔记");
    await alice.getByText("野餐清单", {exact: true}).waitFor();
    await login(bob, "family-b");
    await bob.locator(".note").filter({hasText: "我的周末"}).click();
    await bob.locator("dialog").getByText(/还书。/).waitFor();
    await click(bob, "关闭");
    await click(bob, "成员与邀请");
    await bob.getByRole("heading", {name: "周末家庭"}).waitFor();
    await click(bob, "家庭共享");
    await bob.getByText("目前没有收到的分享。").waitFor();
    assert.equal(await btn(bob, "阅读").count(), 0);
    await exerciseFamilyTasks(alice, bob, peer);
    await require("./browser_availability.cjs")(peer, bob, alice, screenshot, restartServer);
    await restartServer();
    await bob.reload();
    await click(bob, "查看活动");
    await bob.getByText("等待双方保存时段").waitFor();
    assert(await btn(bob, "计算共同时间").isDisabled());
    assert.equal(await btn(bob, "撤回我的时段").count(), 0);
    console.log("PASS: revocation and empty personal selection survive a server restart.");
    const component = manage(["component", "register", "components/line-count/manifest.json", "components/line-count/module.wat"]);
    manage(["component", "allow", component, "family-a"]);
    await require("./browser_workbench.cjs")(alice, bob, peer, origin, restartServer);
    if (process.env.CIOS_TEST_MODEL === "1") await require("./browser_model.cjs")(alice, bob, peer, origin);
    assert.deepEqual(errors, []);
    console.log("PASS: two browser sessions, private notes and reload, invite, accept, read-only share, revoke and stale read, mobile width, logout isolation, membership and revocation after signing back in.");
    console.log("PASS: three browser sessions, task creation retry, member-only handoff, stale revision, return, recall, completion, archival, and task deep link after login.");
  } finally {
    try { if (browser) await browser.close(); }
    finally {
      if (server && server.exitCode === null && !server.signalCode) {
        const exit = once(server, "exit");
        server.kill();
        await exit;
      }
      fs.rmSync(state, {recursive: true, force: true});
    }
  }
}
run().catch(err => {console.error(err); process.exitCode = 1;});
