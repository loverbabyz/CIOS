const assert = require("node:assert/strict");

module.exports = async function exercise([reviewer, analyst], click) {
  for (const [page, role] of [[reviewer, "changes"], [analyst, "tests"]]) {
    await click(page, "我的能力");
    await page.getByLabel(/发布职责/).selectOption(role);
    await click(page, "保存发布职责");
    await page.getByText("已保存本空间的发布职责。", {exact:true}).waitFor();
  }
  await click(reviewer, "工作台首页");
  await reviewer.getByLabel("协作目标", {exact:true}).fill("核对发布变更和测试结果，同时从手机钥匙连接日志中找出超时线索。");
  await click(reviewer, "分发协作目标");
  const panel = "跨 Agent 分工与证据";
  await reviewer.getByRole("heading", {name:panel}).waitFor({timeout:135000});
  const parent = reviewer.url();
  const branch = async (page, name) => {
    await page.goto(parent);
    await click(page.locator(".row").filter({hasText:name}), "查看分工与证据");
    await page.getByRole("button", {name:"返回跨 Agent 总报告"}).waitFor();
  };
  await branch(reviewer, "发布核对 · 1.0");
  await click(reviewer, "授权发布变更清单");
  await click(reviewer, "授权并核对");
  await reviewer.getByRole("button", {name:"更换发布变更清单"}).waitFor();
  await branch(analyst, "发布核对 · 1.0");
  await click(analyst, "授权测试结果清单");
  await click(analyst, "授权并核对");
  await analyst.getByText("CHG-102 · 缺少测试记录", {exact:true}).waitFor();
  await click(analyst, "补充测试结果");
  await click(analyst, "授权并核对");
  await analyst.getByText("CHG-102 · 通过", {exact:true}).waitFor();
  await branch(analyst, "Digital Key 诊断 · 0.5.0");
  await click(analyst, "选择日志并授权");
  await click(analyst, "同意分析并交付摘要");
  await analyst.getByText(/组件结果.*DKRA-IOS-001（L1）/).waitFor();
  await reviewer.goto(parent);
  await click(reviewer, "验收这份报告");
  await click(reviewer, "确认验收");
  await reviewer.getByText("已验收 · demo-reviewer", {exact:true}).click();
  const version = await reviewer.getByText(/报告版本 [a-f0-9]{64}/).innerText();
  await analyst.goto(parent);
  await analyst.getByText("已验收 · demo-reviewer", {exact:true}).click();
  assert.equal(await analyst.getByText(/报告版本 [a-f0-9]{64}/).innerText(), version);
  assert(await analyst.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await branch(analyst, "Digital Key 诊断 · 0.5.0");
  await click(analyst, "撤回我的授权");
  await click(analyst, "确认撤回");
  await analyst.getByRole("dialog").waitFor({state:"hidden"});
  await click(reviewer, "刷新报告");
  await reviewer.getByText("已验收 · demo-reviewer", {exact:true}).waitFor({state:"hidden"});
  assert.equal(await reviewer.getByRole("button", {name:"验收这份报告"}).count(), 0);
  console.log("跨 Agent 网页验收通过，双方同版签收，分析员撤回日志后总回执失效。");
};
