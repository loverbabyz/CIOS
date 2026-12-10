const assert = require("node:assert/strict");
const click = (page, name) => page.getByRole("button", {name, exact: true}).click();

module.exports = async function modelWorkflow(alice, bob, peer, origin) {
  const clientDispatch = [];
  for (const page of [alice, bob]) page.on("request", request => {
    if (/\/agent\/(dispatch|execute)$/.test(request.url())) clientDispatch.push(request.url());
  });
  for (const p of [alice, bob]) {
    await p.goto(origin + "/workbench/#tools");
    await p.getByRole("heading", {name: "获准使用的组件"}).waitFor();
    assert.equal(await p.getByRole("button", {name: "使用此离线模型"}).count(), 0);
    assert.equal(await p.getByRole("button", {name: "模型配置", exact: true}).count(), 0);
    await p.goto(origin + "/workbench/#models");
    await p.getByText("模型配置已移至 CIOS 基座的「设置 → 模型」。").waitFor();
    assert.equal(new URL(p.url()).hash, "#desk");
  }
  await click(alice, "协作目标");
  const group = alice.locator("section").filter({has: alice.getByRole("heading", {name: "合成验收组", exact: true})});
  await click(group, "用大模型拆解目标");
  await alice.getByLabel("你希望大家一起完成什么？").fill("请两人各自核对自己的物资名称和库存数量并报告。");
  await alice.getByLabel("family-b", {exact: true}).check();
  await click(alice, "生成分工草案");
  await alice.getByRole("heading", {name: "核对分工草案"}).waitFor({timeout: 135000});
  assert.equal(await alice.locator("dialog ol li").count(), 2);
  await click(alice, "确认发布计划");
  await alice.getByRole("button", {name: "授权我的 Agent"}).waitFor();
  const report = alice.url();
  await peer.goto(report);
  await peer.getByText(/内容不可用/).waitFor();
  await bob.goto(report);
  for (const [p, label] of [[alice, "合成水杯库存为 36 个。"], [bob, "合成号码布库存为 28 件。"]]) {
    await click(p, "授权我的 Agent");
    const requests = [];
    const track = r => { if (r.method() === "POST") requests.push(new URL(r.url()).pathname); };
    p.on("request", track);
    await click(p, "新增本次资料");
    await p.getByLabel("私人输入（请使用合成资料）").fill(label);
    await click(p, "保存到我的空间");
    await p.getByText(/请核对原文，再确认本次授权/).waitFor();
    p.off("request", track);
    assert.equal(requests.length, 1);
    assert.match(requests[0], /^\/api\/spaces\/[\da-f-]+\/resources$/);
    assert.equal(p.url(), report);
    assert.equal(await p.locator("dialog pre").textContent(), label);
    await click(p, "确认授权本次任务");
    await p.getByRole("dialog").waitFor({state: "hidden", timeout: 260000});
  }
  await Promise.all([alice.goto("about:blank"), bob.goto("about:blank")]);
  await Promise.all([alice.goto(report), bob.goto(report)]);
  for (const [p, value] of [[alice, "36"], [bob, "28"]]) {
    await p.getByRole("button", {name: "复核我的结果"}).waitFor({timeout: 260000});
    await click(p, "复核我的结果");
    const review = await p.getByRole("dialog").innerText();
    assert.ok(review.includes(value) && review.includes("Agent 复核") && review.includes("仅你可见"));
    if (p === bob) await p.getByLabel("要分享的结论").fill("号码布已清点。");
    await p.getByLabel("本人复核").selectOption("ready");
    await click(p, "确认分享本次结果");
    await p.getByRole("dialog").waitFor({state: "hidden"});
  }
  await click(alice, "刷新报告");
  await click(alice, "退回给 family-b 补正");
  await alice.getByLabel("请说明哪里需要补正").fill("请补上号码布数量和单位。");
  await click(alice, "确认退回");
  await alice.getByText("已退回，等待该成员补正并重新分享。").waitFor();
  assert.equal(await alice.getByRole("button", {name: "验收这份报告"}).count(), 0);
  await click(bob, "协作目标");
  const entry = bob.locator(".row").filter({hasText: "补正我的结论"});
  await click(entry, "去处理");
  await click(bob, "补正我的结论");
  assert.equal(await bob.getByLabel("要分享的结论").inputValue(), "号码布已清点。");
  await click(bob, "查看我的授权原文");
  await bob.getByRole("dialog").locator("pre").filter({hasText: "合成号码布库存为 28 件。"}).waitFor();
  await bob.getByLabel("本人复核").selectOption("ready");
  await click(bob, "确认重新分享");
  await bob.getByText("请按补正要求更新要分享的结论。").waitFor();
  await bob.getByLabel("要分享的结论").fill("清单确认号码布库存为 28 件。");
  await click(bob, "确认重新分享");
  await bob.getByRole("dialog").waitFor({state: "hidden"});
  await click(alice, "刷新报告");
  await alice.getByText("本人修订的结论 · 清单确认号码布库存为 28 件。", {exact: true}).waitFor();
  await click(alice, "验收这份报告");
  await click(alice, "确认验收");
  await alice.getByText("已验收 · family-a", {exact: true}).waitFor();
  await click(bob, "刷新报告");
  await bob.getByText("已验收 · family-a", {exact: true}).waitFor();
  await click(bob, "撤回我的授权");
  await click(bob, "确认撤回");
  await bob.getByText("你的贡献已从报告移除。").waitFor();
  await click(alice, "刷新报告");
  await alice.getByRole("heading", {name: "等待成员提交"}).waitFor();
  assert.equal(await alice.getByText("已验收 · family-a", {exact: true}).count(), 0);
  assert.deepEqual(clientDispatch, []);
  console.log("PASS: browser model plan, background execution, private review, targeted return, inbox, correction, receipt and withdrawal; no client dispatch.");
};
