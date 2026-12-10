const assert = require("node:assert/strict");

module.exports = async function retest([reviewer, analyst], click) {
  const baseline = reviewer.url();
  await click(reviewer, "发起行动后复测");
  await click(reviewer, "发送复测给分析员");
  await reviewer.getByText("已发起复测，等待分析员重新选择日志并授权。").waitFor();
  const second = reviewer.url();
  assert.notEqual(second, baseline);
  await click(analyst, "刷新报告");
  await click(analyst, "查看复测");
  await click(analyst, "选择日志并授权");
  const dialog = analyst.getByRole("dialog");
  assert.equal(await dialog.getByLabel("本次日志").inputValue(), "");
  await dialog.getByLabel("本次日志").selectOption("example-start");
  await click(dialog, "同意分析并交付摘要");
  await analyst.getByText(/诊断摘要已交给/).waitFor();
  await click(reviewer, "刷新报告");
  assert.equal(await reviewer.getByRole("table").count(), 0);
  await click(reviewer, "验收这份报告");
  await click(reviewer, "确认验收");
  for (const page of [reviewer, analyst]) {
    await click(page, "刷新报告");
    const table = page.getByRole("table");
    await table.waitFor();
    const cells = label => table.getByRole("row").filter({has: page.getByRole("rowheader", {name: label})}).getByRole("cell");
    assert.deepEqual(await cells("事件数").allTextContents(), ["2", "1"]);
    assert.deepEqual(await cells("会话数").allTextContents(), ["1", "1"]);
    assert.deepEqual(await cells("候选规则").allTextContents(), ["DKRA-IOS-001（L1）。", "未匹配。"]);
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await click(page, "查看行动前的报告");
    await page.getByRole("button", {name: "查看复测"}).waitFor();
    assert.equal(page.url(), baseline);
  }
  return second;
};
