const assert = require("node:assert/strict");

module.exports = async function exercise([reviewer, analyst], click, options = {}) {
  const group = options.group || "合成数字钥匙复核组";
  const analystName = options.analyst || "demo-analyst";
  const reviewerName = options.reviewer || "demo-reviewer";
  const goal = options.goal || "请从这份手机钥匙连接记录里找出超时线索，交给我复核。";
  await click(reviewer, "协作目标");
  const groupPanel = reviewer.locator("section").filter({has: reviewer.getByRole("heading", {name: group, exact: true})});
  await click(groupPanel, "三个 Agent 协作诊断");
  const dialog = reviewer.getByRole("dialog");
  assert.equal(await dialog.getByRole("combobox").count(), 0);
  await dialog.getByLabel("诊断目标", {exact: true}).fill(goal);
  await click(dialog, "提交诊断目标");
  const heading = reviewer.getByRole("heading", {name: "三个 Agent 的处理记录"});
  await heading.waitFor({timeout: 135000});
  const url = reviewer.url();
  const plan = heading.locator("..");
  assert((await plan.innerText()).includes(analystName + " · Digital Key 0.5.0"));
  assert.equal(await reviewer.getByRole("button", {name: "验收这份报告"}).count(), 0);
  await analyst.goto(url);
  await click(analyst, "选择日志并授权");
  const grant = analyst.getByRole("dialog");
  assert((await grant.innerText()).includes("授权分析 Agent 与验证 Agent"));
  await click(grant, "同意分析并交付摘要");
  await analyst.getByText("诊断摘要已交给 " + reviewerName + " 复核。").waitFor();
  await click(reviewer, "刷新报告");
  await reviewer.getByText(/^已独立核对日志摘要/).waitFor();
  await reviewer.getByText(/组件结果.*DKRA-IOS-001（L1）/).waitFor();
  const report = await reviewer.locator("main").innerText();
  assert.match(report, /事件数 2 · 会话数 1/);
  assert.doesNotMatch(report, /synthetic-session|connect_timeout/);
  assert(await reviewer.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  if (options.leaveReady) return url;
  await click(reviewer, "验收这份报告");
  await click(reviewer, "确认验收");
  const versions = [];
  for (const p of [reviewer, analyst]) {
    await click(p, "刷新报告");
    await p.getByText("已验收 · " + reviewerName, {exact: true}).click();
    versions.push(await p.getByText(/报告版本 [0-9a-f]{64}/).innerText());
  }
  assert.equal(versions[0], versions[1]);
  if (!options.keepSigned) {
    await click(analyst, "撤回我的授权");
    await click(analyst, "确认撤回");
    await click(reviewer, "刷新报告");
    await reviewer.getByText("等待成员提交", {exact: true}).waitFor();
    assert.equal(await reviewer.getByText("已验收 · " + reviewerName, {exact: true}).count(), 0);
  }
  console.log("通过：只填目标自动分发，分析员授权，Digital Key 分析，独立验证，两端签收回读。");
  return url;
};
