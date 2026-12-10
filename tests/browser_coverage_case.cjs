const assert = require("node:assert/strict");

module.exports = async function coverageCase(pages, click) {
  const [alice] = pages;
  const draft = alice.getByRole("dialog");
  const topics = ["补货", "到货", "领用", "退库"];
  async function generate(count) {
    await draft.getByLabel("拆成几项").selectOption(String(count));
    await click(draft, "生成子任务草案");
    await draft.getByRole("heading", {name: "核对并行分工"}).waitFor({timeout: 150000});
  }
  const publish = draft.getByRole("button", {name: "确认发布子任务", exact: true});
  await click(alice, "让 Agent 拆分");
  await generate(3);
  await draft.getByText("缺项 · 退库登记条数", {exact: true}).waitFor();
  assert.equal(await publish.count(), 0);
  await click(draft, "补正分工草案");
  await click(draft, "重新核对草案");
  await draft.getByRole("heading", {name: "核对并行分工"}).waitFor({timeout: 150000});
  await draft.getByText("缺项 · 退库登记条数", {exact: true}).waitFor();
  await click(draft, "补正分工草案");
  await click(draft, "添加子任务");
  await draft.getByLabel("子任务 4 执行内容").fill("统计退库登记条数");
  await draft.getByLabel("子任务 4 验收标准").fill("逐行核对退库登记条数并提交计数结果。");
  await click(draft, "重新核对草案");
  await draft.getByRole("heading", {name: "原议案逐项核对 · 5 / 5"}).waitFor({timeout: 150000});
  assert(await publish.isVisible());
  await click(draft, "重新拆分");
  await generate(3);
  await draft.getByText("缺项 · 退库登记条数", {exact: true}).waitFor();
  await click(draft, "重新拆分");
  assert.equal(await draft.getByLabel("拆成几项").inputValue(), "4");
  await generate(4);
  await draft.getByRole("heading", {name: "原议案逐项核对 · 5 / 5"}).waitFor();
  assert(await alice.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await publish.click();
  await alice.getByText(/^已提交 0 \/ 4/).waitFor();
  await Promise.all(pages.map(async (page, i) => {
    await click(page, "刷新报告");
    const card = page.getByRole("article").filter({has: page.getByRole("heading", {name: new RegExp(topics[i])})});
    await click(card, "认领任务");
    await click(card, "开始执行");
    await click(card, "提交执行结果");
    await page.getByLabel("完成了什么？").fill(topics[i] + "登记 " + (i + 1) + " 条。");
    await click(page, "确认提交结果");
    await card.getByText("已提交", {exact: true}).waitFor();
  }));
  await click(alice, "刷新报告");
  await click(alice, "汇总验收子任务");
  await alice.getByLabel("汇总验收结论").fill("四份结果已核对，包含退库 4 条。");
  await click(alice, "确认汇总验收");
  const versions = new Set();
  for (const page of pages) {
    await click(page, "刷新报告");
    await page.getByText("四份结果已核对，包含退库 4 条。", {exact: true}).waitFor();
    versions.add(await page.getByText(/^结果版本 · [0-9a-f]{64}$/).innerText());
  }
  assert.equal(versions.size, 1);
  console.log("PASS: four real browser accounts, missing return blocked, recheck and edit, regenerate four, independent claims and submissions, shared receipt.");
};
