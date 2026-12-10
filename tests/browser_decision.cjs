// Start the same synthetic workspace as a desktop double-click. Keep credentials in memory.
const assert = require("node:assert/strict");
const {spawn} = require("node:child_process");
const {once} = require("node:events");
const path = require("node:path");
const {createInterface} = require("node:readline");
const {chromium} = require("playwright-core");

const click = (p, name) => p.getByRole("button", {name, exact: true}).click();
async function agree(p) {
  await click(p, "同意本轮议案");
  await click(p, "确认同意");
  await p.getByRole("dialog").waitFor({state: "hidden"});
}

async function check() {
  const root = path.resolve(__dirname, "..");
  const action = process.argv.includes("--action");
  const parallel = process.argv.includes("--parallel");
  const coverage = process.argv.includes("--coverage");
  const diagnostic = process.argv.includes("--diagnostic");
  const agents = process.argv.includes("--diagnostic-agents");
  const scheduler = process.argv.includes("--scheduler");
  const goal = scheduler || agents || process.argv.includes("--diagnostic-goal");
  const launcher = goal ? "体验自然语言诊断.command" : diagnostic ? "体验企业诊断协作.command" : coverage ? "体验议案漏项补正.command" :
    (parallel ? "体验并行子任务.command" : (action ? "体验议案任务.command" : "体验三人会签.command"));
  const wheelArg = process.argv.indexOf("--wheel");
  const server = spawn(path.join(root, launcher), (diagnostic || goal) && wheelArg !== -1 ? ["--wheel", process.argv[wheelArg+1]] : [],
    {cwd: root, stdio: ["ignore", "pipe", "inherit"]});
  const stopped = once(server, "exit");
  const timeout = setTimeout(() => server.kill("SIGINT"), 600000);
  let browser;
  try {
    let url;
    const accounts = new Map();
    for await (const line of createInterface({input: server.stdout})) {
      if (/^(模型协作工作台|企业诊断工作台)/.test(line)) url = line.trim().split(/\s+/).pop();
      const credential = line.match(/^(demo-(?:alice|bob|chen|dai|reviewer|analyst)) (\S+)$/);
      if (credential) accounts.set(credential[1], credential[2]);
      if (line.startsWith("Control-C")) break;
    }
    assert.match(url || "", goal ? /^http:\/\/127\.0\.0\.1:\d+\/workbench\/#goals$/ : /^http:\/\/127\.0\.0\.1:\d+\/workbench\/#mission\//);
    assert.equal(accounts.size, diagnostic || goal ? 2 : coverage ? 4 : 3);
    browser = await chromium.launch({executablePath: process.env.CIOS_TEST_BROWSER ||
      "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", chromiumSandbox: true});
    const pages = [];
    for (const [name, password] of accounts) {
      const page = await browser.newPage({viewport: {width: 390, height: 844}});
      await page.goto(url);
      await page.getByLabel("用户名").fill(name);
      await page.getByLabel("密码", {exact: true}).fill(password);
      await click(page, "登录");
      await page.getByRole("heading", {name: goal ? "合成数字钥匙复核组" : "第 1 轮议案"}).waitFor();
      assert.equal(page.url(), url);
      pages.push(page);
    }
    const [alice, bob, chen] = pages;
    if (scheduler) return await require("./browser_scheduler.cjs")(pages, click);
    if (agents) {
      await require("./browser_diagnostic_agents.cjs")(pages, click);
      return;
    }
    if (goal) {
      await require("./browser_diagnostic_goal_case.cjs")(pages, click);
      return;
    }
    if (diagnostic) {
      await require("./browser_diagnostic_case.cjs")(pages, click);
      return;
    }
    if (coverage) {
      await require("./browser_coverage_case.cjs")(pages, click);
      return;
    }
    if (parallel) {
      await require("./browser_parallel_case.cjs")(pages, click);
      return;
    }
    if (action) {
      await require("./browser_task_case.cjs")(pages, click);
      return;
    }
    await click(bob, "协作目标");
    await click(bob.locator(".row").filter({hasText: "会签当前议案"}), "去处理");
    await agree(alice);
    await agree(bob);
    await click(chen, "刷新报告");
    await chen.getByText("同意 2 / 3", {exact: true}).waitFor();
    assert.equal(await chen.getByText("全员已会签 · 查看回执").count(), 0);
    await click(chen, "要求修改议案");
    await chen.getByLabel("需要修改什么？").fill("补充负责人。");
    await click(chen, "确认提出异议");
    await chen.getByText("同意 0 / 3", {exact: true}).waitFor();
    await click(alice, "刷新报告");
    await click(alice, "拟定行动议案");
    await alice.getByLabel("建议大家共同采取什么行动？").fill("Alice 在开场前补齐饮用水 4 瓶。");
    await click(alice, "提交全员会签");
    await alice.getByRole("heading", {name: "第 2 轮议案"}).waitFor();
    // Bob still has round one's page and attempts to object to that obsolete proposal.
    await click(bob, "要求修改议案");
    await bob.getByLabel("需要修改什么？").fill("旧页面的意见");
    await click(bob, "确认提出异议");
    await bob.getByText("报告或议案已变化，请核对最新版本。").waitFor();
    await click(chen, "刷新报告");
    await Promise.all(pages.map(agree));
    const versions = new Set();
    for (const p of pages) {
      await click(p, "刷新报告");
      await p.getByText("全员已会签 · 查看回执", {exact: true}).click();
      versions.add(await p.getByText(/^议案版本 · [0-9a-f]{64}$/).innerText());
      assert(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    }
    assert.equal(versions.size, 1);
    await click(chen, "撤回我的授权");
    await click(chen, "确认撤回");
    await chen.getByText("你的贡献已从报告移除。").waitFor();
    await click(alice, "刷新报告");
    await alice.getByRole("heading", {name: "等待成员提交"}).waitFor();
    assert.equal(await alice.getByText("全员已会签 · 查看回执").count(), 0);
    // A regular workbench user can start another joint mission from the model planner.
    await click(alice, "协作目标");
    await click(alice, "用大模型拆解目标");
    await alice.getByLabel("你希望大家一起完成什么？").fill("请三人各自核对饮用水的件数并共同决定补货。");
    for (const n of ["demo-bob", "demo-chen"]) await alice.getByLabel(n, {exact: true}).check();
    await click(alice, "生成分工草案");
    await alice.getByRole("heading", {name: "核对分工草案"}).waitFor({timeout: 135000});
    await alice.getByLabel("验收方式").selectOption("unanimous");
    await click(alice, "确认发布计划");
    await alice.getByRole("heading", {name: "共同决策"}).waitFor();
    assert.notEqual(alice.url(), url);
    console.log("PASS: three browser logins, inbox, objection, stale ballot, concurrent approvals, identical receipt, withdrawal, new joint mission from workbench.");
  } finally {
    clearTimeout(timeout);
    if (browser) await browser.close();
    if (server.exitCode === null && !server.signalCode) server.kill("SIGINT");
    await stopped;
  }
}
check().catch(error => { console.error(error.message); process.exitCode = 1; });
