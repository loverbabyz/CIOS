const assert = require("node:assert/strict");
const click = (page, name) => page.getByRole("button", {name, exact: true}).click();

module.exports = async function workbench(alice, bob, peer, origin, restart) {
  // Give all three users membership. Only two will be named in the goal.
  for (const p of [alice, bob, peer]) await p.goto(origin + "/workbench/#spaces");
  const addresses = [];
  for (const p of [bob, peer]) addresses.push(await p.getByLabel("交给本域的空间创建者").inputValue());
  await click(alice, "创建协作空间");
  await alice.getByLabel("空间名称").fill("合成验收组");
  await click(alice, "创建空间");
  const group = p => p.locator("section").filter({has: p.getByRole("heading", {name: "合成验收组", exact: true})});
  for (const [i,p] of [bob, peer].entries()) {
    await click(group(alice), "邀请成员");
    await alice.getByLabel("对方的邀请地址").fill(addresses[i]);
    await click(alice, "发送邀请");
    await p.reload();
    await click(p, "接受邀请");
    await group(p).waitFor();
  }
  await click(alice, "我的能力");
  await click(alice, "保存私人输入");
  const draft = alice.getByLabel("私人输入（请使用合成资料）");
  const text = "synthetic-private-input\nsecond synthetic line";
  await draft.fill(text);
  // A standalone workbench follows the OS with the form and unsaved input still in place.
  for (const [colorScheme, background] of [["dark", "rgb(35, 35, 36)"], ["light", "rgb(255, 255, 255)"]]) {
    await alice.emulateMedia({colorScheme});
    assert.equal(await draft.evaluate(field => getComputedStyle(field).backgroundColor), background);
    assert.equal(await draft.inputValue(), text);
  }
  await alice.emulateMedia({colorScheme: null});
  await click(alice, "保存到我的空间");
  await alice.getByText("已保存，可以选择组件运行。").waitFor();
  await click(alice, "运行组件");
  await alice.getByRole("dialog").getByRole("combobox", {name: /私人输入/}).selectOption({label: "synthetic-private-input"});
  await click(alice, "确认运行");
  await alice.getByText(/synthetic-lines 1.0.0 · 结果 2/).waitFor();
  await click(alice, "协作目标");
  await click(group(alice), "发起协作目标");
  await alice.getByLabel("目标名称").fill("合成版本检查");
  await alice.getByLabel("family-b", {exact: true}).check();
  await click(alice, "创建目标");
  await alice.getByRole("heading", {name: "合成版本检查"}).waitFor();
  const url = alice.url();
  await peer.goto(url);
  await peer.getByText(/内容不可用/).waitFor();
  assert.equal(await peer.getByText("合成版本检查").count(), 0);
  await click(alice, "提交我的进展");
  await alice.getByLabel("我的状态").selectOption("ready");
  await alice.getByLabel("给参与者的结论").fill("两行合成输入已核对。");
  await alice.getByLabel("附上本人的运行证据").selectOption({index: 2});
  await alice.getByText(/将分享：synthetic-lines 1.0.0 · 结果 2/).waitFor();
  await click(alice, "确认分享给参与者");
  await alice.getByText(/本人陈述 · 两行/).waitFor();
  await restart();
  await bob.goto(url);
  await bob.getByText(/CIOS 运行证据 · synthetic-lines 1.0.0 · 结果 2/).waitFor();
  assert.equal(await bob.getByText(/synthetic-private-input/).count(), 0);
  await click(bob, "提交我的进展");
  await bob.getByLabel("我的状态").selectOption("ready");
  await bob.getByLabel("给参与者的结论").fill("独立复核已完成。");
  await click(bob, "确认分享给参与者");
  await bob.getByRole("heading", {name: "全员已提交完成结论"}).waitFor();
  await click(alice, "刷新报告");
  await click(alice, "验收这份报告");
  await click(alice, "确认验收");
  await alice.getByText("已验收 · family-a", {exact: true}).waitFor();
  await click(bob, "刷新报告");
  await bob.getByText("已验收 · family-a", {exact: true}).waitFor();
  await click(alice, "撤回我的贡献");
  await click(alice, "确认撤回");
  await click(bob, "刷新报告");
  await bob.getByRole("heading", {name: "等待成员提交"}).waitFor();
  assert.equal(await bob.getByText(/两行合成输入已核对|CIOS 运行证据/).count(), 0);
  assert.equal(await bob.getByText("已验收 · family-a", {exact: true}).count(), 0);
  assert.ok(await bob.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  console.log("PASS: fixed-audience project, real private Wasm, evidence preview, multi-user report, third user denial, restart, withdrawal and mobile width.");
};
