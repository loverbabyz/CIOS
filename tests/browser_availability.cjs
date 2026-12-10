const assert = require("node:assert/strict");

module.exports = async function exerciseAvailability(alice, bob, admin, screenshot, restartServer) {
  const btn = (p, name) => p.getByRole("button", {name, exact: true});
  const click = (p, name) => btn(p, name).click();
  const title = "合成家庭活动";
  for (const page of [alice, bob, admin]) await click(page, "活动时段");
  await click(alice, "发起活动");
  await alice.getByLabel("活动名称").fill(title);
  await alice.getByLabel("活动日期（北京时间）").fill("2099-12-12");
  await alice.getByLabel("另一位参加人").selectOption({label: "family-b"});
  await click(alice, "创建活动");
  await alice.getByRole("dialog", {name: title}).waitFor();
  async function afternoon(p) {
    await p.locator("summary").filter({hasText: "下午"}).click();
  }
  async function saved(p, text) {
    await click(p, "保存我的时段");
    await p.getByText("当前选择 · " + text, {exact: true}).waitFor();
    await p.getByRole("button", {name: "撤回我的时段"}).waitFor();
  }
  await afternoon(alice);
  for (const time of ["12:00", "12:30", "13:00"]) await alice.getByLabel(time, {exact: true}).check();
  await saved(alice, "12:00–13:30");
  assert(await btn(alice, "授权本次计算").isDisabled());
  await click(bob, "刷新活动");
  await click(bob, "查看活动");
  await afternoon(bob);
  assert.equal(await bob.locator("input:checked").count(), 0);
  for (const time of ["12:30", "13:00", "15:00"]) await bob.getByLabel(time, {exact: true}).check();
  await saved(bob, "12:30–13:30、15:00–15:30");
  assert(await btn(bob, "计算共同时间").isDisabled());
  await click(alice, "刷新状态");
  await click(alice, "委托对方 Agent 找时间");
  await alice.getByText("已发出，等待对方接受", {exact: true}).waitFor();
  assert.equal(await btn(alice, "接受并让我的 Agent 回复").count(), 0);
  await restartServer();
  await click(bob, "刷新状态");
  // Deliver the same acceptance twice, as two overlapping retries from this signed-in member.
  await bob.route("**/first-slot/accept", async route => {
    const replies = await Promise.all([route.fetch(), route.fetch()]);
    assert.deepEqual(replies.map(r => r.status()).sort(), [200, 201]);
    await route.fulfill({response: replies[0]});
  }, {times: 1});
  await click(bob, "接受并让我的 Agent 回复");
  await bob.getByText("回执已就绪", {exact: true}).waitFor();
  await click(alice, "刷新状态");
  await click(alice, "读取 Agent 回执");
  await alice.getByText("Agent 回执 · 12:30–13:00", {exact: true}).waitFor();
  assert(await btn(alice, "计算共同时间").isDisabled());
  await click(bob, "撤销这次委托");
  await bob.getByText("委托已撤销", {exact: true}).waitFor();
  await click(alice, "读取 Agent 回执");
  await alice.getByText("委托或时段已变化，请核对当前状态。", {exact: true}).waitFor();
  assert.equal(await alice.getByText("Agent 回执 · 12:30–13:00", {exact: true}).count(), 0);
  console.log("PASS: two addressed personal agents, explicit acceptance, one-slot receipt and stale-page revocation.");
  await click(bob, "授权本次计算");
  await bob.getByText("你已授权 · 对方待授权", {exact: true}).waitFor();
  await click(alice, "刷新状态");
  await click(alice, "授权本次计算");
  await click(alice, "计算共同时间");
  await alice.getByText("共同可用 · 12:30–13:30", {exact: true}).waitFor();
  assert.equal(await alice.getByText(/15:00–15:30/).count(), 0);
  await click(bob, "刷新状态");
  await click(bob, "计算共同时间");
  await bob.getByText("共同可用 · 12:30–13:30", {exact: true}).waitFor();
  assert(await bob.evaluate(() => document.documentElement.scrollWidth <= innerWidth &&
    document.querySelector("dialog").scrollWidth <= document.querySelector("dialog").clientWidth));
  await screenshot(bob, "availability-result");
  await click(admin, "刷新活动");
  await admin.getByText("还没有你参与的活动。", {exact: true}).waitFor();
  assert.equal(await admin.getByText(title).count(), 0);
  await click(bob, "撤回我的时段");
  await bob.getByText("等待双方保存时段", {exact: true}).waitFor();
  await click(alice, "计算共同时间");
  await alice.getByText("授权或版本已变化，请按当前状态操作。", {exact: true}).waitFor();
  assert.equal(await alice.getByText("共同可用 · 12:30–13:30").count(), 0);
  assert(await btn(alice, "计算共同时间").isDisabled());
  await click(alice, "关闭");
  await alice.reload();
  await alice.getByRole("heading", {name: "活动时段", exact: true}).waitFor();
  await click(alice, "查看活动");
  await alice.getByText("等待双方保存时段").waitFor();
  console.log("PASS: two private availability selections, separate consent, intersection, third-party owner isolation, mobile width and revocation from an open result.");
};
