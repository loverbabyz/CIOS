const assert = require("node:assert/strict");

module.exports = async function taskCase(pages, click) {
  for (const page of pages) page.setDefaultTimeout(20000);
  const [alice, bob, chen] = pages;
  await click(alice, "转为执行任务");
  await click(alice, "创建任务");
  await alice.getByText("待认领", {exact: true}).waitFor();
  await click(chen, "刷新报告");
  await chen.getByRole("button", {name: "认领任务"}).waitFor();
  await click(bob, "协作目标");
  await click(bob.locator(".row").filter({hasText: "认领议案任务"}), "去处理");
  await click(bob, "认领任务");
  await bob.getByText("已认领", {exact: true}).waitFor();
  await click(chen, "认领任务");
  await chen.getByText("任务状态已变化，请核对当前执行人和进度。").waitFor();
  await click(bob, "开始执行");
  await click(bob, "运行我的组件");
  await click(bob, "synthetic-lines");
  await bob.getByRole("dialog").getByLabel("私人输入").selectOption({label: "合成补货登记 A"});
  await click(bob, "确认运行");
  await bob.getByText("组件已完成，证据只保存在你的空间。").waitFor();
  await click(bob, "提交执行结果");
  await bob.getByLabel("完成了什么？").fill("四条合成补货登记均已核对。");
  const evidence = bob.getByLabel("附上本次执行期间的组件摘要");
  const entry = evidence.locator("option").filter({hasText: "synthetic-lines 1.0.0 · 结果 4"});
  await evidence.selectOption(await entry.getAttribute("value"));
  await click(bob, "确认提交结果");
  await bob.getByText("待验收", {exact: true}).waitFor();
  await click(alice, "协作目标");
  await click(alice.locator(".row").filter({hasText: "验收执行结果"}), "去处理");
  await click(alice, "验收执行结果");
  await click(alice, "确认验收");
  await alice.getByText("已验收", {exact: true}).waitFor();
  for (const page of pages) {
    await click(page, "刷新报告");
    const panel = page.locator("section").filter({has: page.getByRole("heading", {name: "议案执行任务"})}).last();
    await panel.getByText("验收人 · demo-alice", {exact: true}).waitFor();
    await panel.getByText("执行人 · demo-bob", {exact: true}).waitFor();
    await panel.getByText("四条合成补货登记均已核对。", {exact: true}).waitFor();
    assert.match(await panel.innerText(), /synthetic-lines 1\.0\.0 · 结果 4/);
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  }
  console.log("PASS: three workbench sessions at 390px, single claim, actual Wasm count of four, private evidence, signed task accepted.");
};
