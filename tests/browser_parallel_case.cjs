const assert = require("node:assert/strict");

module.exports = async function parallelCase(pages, click) {
  const [alice, bob, chen] = pages;
  await click(alice, "让 Agent 拆分");
  await click(alice, "生成子任务草案");
  await alice.getByRole("heading", {name: "核对并行分工"}).waitFor({timeout: 135000});
  const draft = alice.getByRole("dialog");
  assert.match(await draft.innerText(), /Qwen2.5/);
  await click(draft, "确认发布子任务");
  await alice.getByText(/^已提交 0 \/ 2/).waitFor();
  const card = (page, topic) => page.getByRole("article").filter({has: page.getByRole("heading", {name: new RegExp(topic)})});
  async function prepare(page, topic, count) {
    await click(page, "协作目标");
    await click(page.locator(".row").filter({hasText: "认领议案任务"}), "去处理");
    const item = card(page, topic);
    await click(item, "认领任务");
    await click(item, "开始执行");
    await click(item, "运行我的组件");
    await click(page, "synthetic-lines");
    await page.getByRole("dialog").getByLabel("私人输入").selectOption({label: "合成" + topic + "登记 A"});
    await click(page, "确认运行");
    await page.getByText("组件已完成，证据只保存在你的空间。").waitFor();
    return async () => {
      await click(item, "提交执行结果");
      await page.getByLabel("完成了什么？").fill(topic + "登记已核对，共 " + count + " 条。");
      const evidence = page.getByLabel("附上本次执行期间的组件摘要");
      const choice = evidence.locator("option").filter({hasText: "synthetic-lines 1.0.0 · 结果 " + count});
      await evidence.selectOption(await choice.getAttribute("value"));
      await click(page, "确认提交结果");
      await item.getByText("已提交", {exact: true}).waitFor();
    };
  }
  const [left, right] = await Promise.all([prepare(bob, "补货", 4), prepare(chen, "到货", 2)]);
  await click(alice, "刷新报告");
  await card(alice, "到货").getByText("执行中", {exact: true}).waitFor();
  assert.equal(await alice.getByText("执行中", {exact: true}).count(), 2);
  await left();
  await click(alice, "刷新报告");
  await alice.getByText(/^已提交 1 \/ 2/).waitFor();
  assert.equal(await alice.getByRole("button", {name: "汇总验收子任务"}).count(), 0);
  await right();
  await click(alice, "协作目标");
  await click(alice.locator(".row").filter({hasText: "汇总验收子任务"}), "去处理");
  await click(alice, "汇总验收子任务");
  await alice.getByLabel("汇总验收结论").fill("已核对两份证据，补货 4 条，到货 2 条。");
  await click(alice, "确认汇总验收");
  const versions = new Set();
  for (const page of pages) {
    await click(page, "刷新报告");
    await page.getByText("已汇总验收", {exact: true}).waitFor();
    await page.getByText("已核对两份证据，补货 4 条，到货 2 条。", {exact: true}).waitFor();
    for (const [topic, who, n] of [["补货", "demo-bob", 4], ["到货", "demo-chen", 2]]) {
      const item = card(page, topic);
      assert((await item.innerText()).includes("执行人 · " + who));
      assert((await item.innerText()).includes("synthetic-lines 1.0.0 · 结果 " + n));
    }
    versions.add(await page.getByText(/^结果版本 · [a-f0-9]{64}$/).innerText());
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  }
  assert.equal(versions.size, 1);
  console.log("PASS: approved proposal split by local model, independent workbench claims and concurrent component runs, partial submission gated, identical aggregate receipt at 390px.");
};
