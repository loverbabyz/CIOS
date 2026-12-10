const assert = require("node:assert/strict");

module.exports = async function followup([reviewer, analyst], click, reviewerName, analystName) {
  await click(reviewer, "拟定诊断后续行动");
  const proposal = reviewer.getByLabel("建议大家共同采取什么行动？");
  assert.match(await proposal.inputValue(), /1 个会话、2 个事件/);
  await proposal.fill("请核对本次超时事件与候选规则的对应关系，并记录仍待验证的原因。");
  await click(reviewer, "提交全员会签");
  await click(reviewer, "同意本轮议案");
  await click(reviewer, "确认同意");
  await reviewer.getByText("同意 1 / 2", {exact: true}).waitFor();
  assert.equal(await reviewer.getByRole("button", {name: "转为执行任务"}).count(), 0);
  await click(analyst, "刷新报告");
  await click(analyst, "同意本轮议案");
  await click(analyst, "确认同意");
  await analyst.getByText("全员已会签 · 查看回执").waitFor();
  await click(reviewer, "刷新报告");
  await click(reviewer, "转为执行任务");
  await reviewer.getByLabel("谁可以认领").selectOption({label: analystName});
  await click(reviewer, "创建任务");
  await reviewer.getByText("待认领", {exact: true}).waitFor();
  await click(analyst, "刷新报告");
  await click(analyst, "认领任务");
  await click(analyst, "开始执行");
  await click(analyst, "提交执行结果");
  const result = "已核对 2 个合成事件，超时记录对应 DKRA-IOS-001（L1）。现有证据无法确定车辆故障原因。";
  await analyst.getByLabel("完成了什么？").fill(result);
  await click(analyst, "确认提交结果");
  await analyst.getByText("待验收", {exact: true}).waitFor();
  await click(reviewer, "刷新报告");
  await click(reviewer, "验收执行结果");
  await click(reviewer, "确认验收");
  await reviewer.getByText("验收人 · " + reviewerName, {exact: true}).waitFor();
  for (const page of [reviewer, analyst]) {
    await click(page, "刷新报告");
    await page.getByText("验收人 · " + reviewerName, {exact: true}).waitFor();
    await page.getByText("执行人 · " + analystName, {exact: true}).waitFor();
    await page.getByText(result, {exact: true}).waitFor();
    await page.getByText("已验收 · " + reviewerName, {exact: true}).click();
    await page.getByText("全员已会签 · 查看回执").click();
    const digest = async pattern => (await page.getByText(pattern).innerText()).match(/[0-9a-f]{64}/)[0];
    const base = await digest(/报告版本 [0-9a-f]{64}/);
    assert.equal(await digest(/依据报告 · [0-9a-f]{64}/), base);
    assert.notEqual(await digest(/议案版本 · [0-9a-f]{64}/), base);
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  }
};
