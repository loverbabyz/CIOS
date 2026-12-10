// Both pages use ordinary users on the real family launcher and its inbox dispatcher.
const assert = require("node:assert/strict");
const click = (page, name) => page.getByRole("button", {name, exact: true}).click();

module.exports = async function exercisePersonal(alice, bob) {
  await alice.locator(".note").filter({hasText: "野餐清单"}).click();
  await click(alice, "存为知识");
  await alice.getByText("知识 · 私人笔记").waitFor();
  await alice.getByLabel("搜索原文").fill("苹果");
  await click(alice, "搜索资料");
  await click(alice, "阅读原文");
  await alice.locator("dialog").getByText(/水、苹果和野餐垫/).waitFor();
  await click(alice, "关闭");
  await click(bob, "个人资料库");
  await bob.getByText("还没有保存知识或记忆。").waitFor();
  await click(alice, "移除引用");
  await click(alice, "确认移除");
  await alice.getByText("还没有保存知识或记忆。").waitFor();
  await click(alice, "个人待办");
  await click(alice, "新建待办");
  const title = "整理合成笔记";
  await alice.getByLabel("待办名称").fill(title);
  await click(alice, "保存待办");
  await click(alice, "设置提醒");
  await alice.getByLabel("最多投递次数").fill("2");
  await click(alice, "保存草案");
  await alice.getByText(/待确认 · 仅投递至我的站内收件箱/).waitFor();
  await alice.getByText("还没有收到提醒。").waitFor();
  await click(bob, "个人待办");
  await bob.getByText("还没有个人待办。").waitFor();
  await click(alice, "确认启用");
  await alice.getByText(/已启用 · 仅投递至我的站内收件箱/).waitFor();
  // Only refresh the inbox. The web process must deliver without a separate CLI call.
  const inbox = alice.locator("section").filter({has: alice.getByRole("heading", {name: "站内收件箱"})});
  let arrived = false;
  for (let attempt = 0; attempt < 12; attempt++) {
    await click(alice, "刷新收件箱");
    try {
      await inbox.getByText(title, {exact: true}).waitFor({timeout: 1000});
      arrived = true;
      break;
    } catch (err) { if (err.name !== "TimeoutError") throw err; }
  }
  assert.ok(arrived, "Family launcher's dispatcher must deliver the due private reminder");
  await click(alice, "暂停");
  await alice.getByText(/已暂停 ·/).waitFor();
  await click(alice, "恢复提醒");
  await alice.getByText(/已启用 ·/).waitFor();
  await click(alice, "撤回计划");
  await click(alice, "确认撤回");
  await alice.getByText(/已撤回 ·/).waitFor();
  await click(bob, "刷新收件箱");
  await bob.getByText("还没有收到提醒。").waitFor();
  assert.equal(await bob.getByText(title, {exact: true}).count(), 0);
  await alice.reload();
  await inbox.getByText(title, {exact: true}).waitFor();
  await click(alice, "标记完成");
  await alice.getByText("已完成", {exact: true}).waitFor();
  await click(alice, "移除待办");
  await click(alice, "确认移除");
  await alice.getByText("还没有收到提醒。").waitFor();
  assert.equal(await alice.getByText(title, {exact: true}).count(), 0);
  console.log("PASS: private knowledge search and removal, personal tasks, consent, real launcher inbox delivery, pause/resume/revoke and user isolation.");
};
