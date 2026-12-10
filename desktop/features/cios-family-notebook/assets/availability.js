"use strict";

function clockLabel(slot) {
  return String(Math.floor(slot / 2)).padStart(2, "0") + (slot % 2 ? ":30" : ":00");
}

function slotRanges(bits) {
  if (!bits) return "";
  return Array.from(bits.matchAll(/1+/g), m => clockLabel(m.index) + "–" +
    clockLabel(m.index + m[0].length)).join("、");
}

function newActivity(group, peers) {
  const title = element("input");
  title.required = true;
  title.maxLength = 100;
  const day = element("input");
  day.type = "date";
  day.required = true;
  day.min = new Intl.DateTimeFormat("sv-SE", {timeZone: "Asia/Shanghai"}).format(new Date());
  const peer = select("选择参加人", peers.map(m => ({id: m.id, name: m.username})));
  const requestId = crypto.randomUUID();
  modal("发起活动", form("创建活动", async () => {
    const activity = await api(groupPath(group) + "/activities",
      {title: title.value, day: day.value, partner: peer.value, requestId});
    await show("availability");
    await openActivity(group, activity.id);
  }, field("活动名称", title), field("活动日期（北京时间）", day), field("另一位参加人", peer)));
}

function slotEditor(bits, onChange) {
  const grid = element("fieldset", undefined, "slot-editor");
  grid.append(element("legend", "我的可用时段 · 每格半小时"));
  const checks = [];
  for (const [band, label] of ["凌晨", "上午", "下午", "晚上"].entries()) {
    const block = element("details");
    const start = 12 * band;
    const summary = element("summary", label + " · " + clockLabel(start) + "–" + clockLabel(start + 12));
    block.append(summary);
    const choices = element("div", undefined, "slot-grid");
    block.append(choices);
    for (let i = start; i < start + 12; i++) {
      const control = element("input");
      control.type = "checkbox";
      control.checked = bits?.[i] === "1";
      const caption = element("label");
      caption.append(control, clockLabel(i));
      choices.append(caption);
      checks.push(control);
    }
    grid.append(block);
  }
  const value = () => checks.map(c => c.checked ? "1" : "0").join("");
  const selection = element("p", "", "hint");
  function update() {
    selection.textContent = "当前选择 · " + (slotRanges(value()) || "无可用时段");
  }
  update();
  grid.append(selection);
  grid.addEventListener("change", () => { update(); onChange(value()); });
  return {grid, value};
}

async function openActivity(group, id) {
  const url = groupPath(group) + "/activities/" + id;
  const container = element("div");
  modal("活动时段", container, "availability");
  function stillOpen() { return dialog.open && container.isConnected; }
  async function refresh() {
    try {
      const activity = await api(url);
      if (stillOpen()) render(activity);
    } catch (err) {
      if (stillOpen()) {
        dialog.close();
        await show("availability", err.message);
      }
    }
  }
  function render(a) {
    $("#dialog-title").textContent = a.title;
    $("#dialog-notice").textContent = "";
    container.replaceChildren();
    const result = element("p", "", "availability-result");
    result.setAttribute("role", "status");
    const agentResult = element("p", "", "availability-result");
    agentResult.setAttribute("role", "status");
    const actions = element("div", undefined, "actions");
    const agentActions = element("div", undefined, "actions");
    const status = a.expired ? "活动日期已过" : !a.bothSaved ? "等待双方保存时段" :
      [a.consented ? "你已授权" : "你待授权", a.partnerConsented ? "对方已授权" : "对方待授权"].join(" · ");
    container.append(element("p", a.day + " · 北京时间（UTC+8） · 与 " + a.partner),
      element("p", status, "availability-status"));
    async function act(action, extra = {}) {
      result.textContent = "";
      try {
        const data = await api(url + "/" + action, {revision: a.revision, ...extra});
        if (!stillOpen()) return;
        if (action === "compute") {
          result.textContent = slotRanges(data.overlap) ? "共同可用 · " + slotRanges(data.overlap) : "没有共同可用时段。";
        } else {
          render(data);
          await show("availability");
        }
      } catch (err) {
        if (!stillOpen()) return;
        await refresh();
        if (stillOpen()) announce(err.status === 409 ? "授权或版本已变化，请按当前状态操作。" : err.message);
      }
    }
    if (!a.expired) {
      const permit = button("授权本次计算", () => act("consent"), "primary");
      const compute = button("计算共同时间", () => act("compute"), "primary");
      const editor = slotEditor(a.ownSlots, value => {
        permit.disabled = !a.bothSaved || a.consented || value !== a.ownSlots;
        compute.disabled = !a.consented || !a.partnerConsented || value !== a.ownSlots;
        result.textContent = "";
        agentResult.textContent = "";
        for (const control of agentActions.querySelectorAll("[data-saved-input]"))
          control.disabled = value !== a.ownSlots;
      });
      permit.disabled = !a.bothSaved || a.consented;
      compute.disabled = !a.consented || !a.partnerConsented;
      container.append(editor.grid,
        element("p", "只有你能查看自己的选择。更改时段后，两人都要重新授权。", "hint"));
      actions.append(button("保存我的时段", () => act("select", {slots: editor.value()})), permit, compute);
    }
    if (a.ownSlots !== null) {
      actions.append(button("撤回我的时段", () => act("withdraw")));
    }
    actions.append(button("刷新状态", refresh));
    container.append(actions, result, element("p",
      "授权仅用于两人本次活动的交集。撤回会清除你的选择并停止后续计算。已看过或复制的结果仍可能被保留。", "hint"));
    const message = a.delegation;
    if (!a.bothSaved || (a.expired && !message)) return;
    const section = element("section", undefined, "section");
    section.append(element("h3", "个人 Agent 委托"), element("p",
      "对方接受后，Agent 在本机按固定规则查找这天最早的共同半小时。计算无需大语言模型，任何一方都可以撤销委托。", "hint"));
    async function exchange(action) {
      agentResult.textContent = "";
      try {
        const data = await api(url + "/first-slot/" + action, {revision: a.revision});
        if (!stillOpen()) return;
        if (action === "result") {
          agentResult.textContent = data.firstSlot === null ? "Agent 回执 · 没有共同半小时" :
            "Agent 回执 · " + clockLabel(data.firstSlot) + "–" + clockLabel(data.firstSlot + 1);
        } else await refresh();
      } catch (err) {
        if (!stillOpen()) return;
        await refresh();
        if (stillOpen()) announce(err.status === 409 ? "委托或时段已变化，请核对当前状态。" : err.message);
      }
    }
    function agentButton(label, action) {
      const control = button(label, () => exchange(action));
      if (action !== "revoke") control.dataset.savedInput = "true";
      agentActions.append(control);
    }
    if (!message) {
      agentButton("委托对方 Agent 找时间", "offer");
    } else {
      const status = message.state === "revoked" ? "委托已撤销" : a.expired ? "委托已到期" : message.state === "answered" ?
        "回执已就绪" : message.outgoing ? "已发出，等待对方接受" : a.partner + " 的 Agent 发来委托";
      section.append(element("p", status));
      if (!a.expired && message.state === "offered" && !message.outgoing) agentButton("接受并让我的 Agent 回复", "accept");
      if (!a.expired && message.state === "answered") agentButton("读取 Agent 回执", "result");
      if (message.state !== "revoked") agentButton("撤销这次委托", "revoke");
    }
    section.append(agentActions, agentResult);
    container.append(section);
  }
  await refresh();
}

async function availabilityView() {
  const families = await groups();
  if (!families.length) {
    const block = empty("先创建或加入一个家庭，再和一位家人协商时间。");
    block.append(" ", button("成员与邀请", () => show("family"), "link"));
    return block;
  }
  const fragment = document.createDocumentFragment();
  for (const group of families) {
    const path = groupPath(group);
    const [{activities}, {members}] = await Promise.all([api(path + "/activities"), api(path + "/members")]);
    const peers = members.filter(m => m.accepted && m.id !== group.membership);
    const block = element("section", undefined, "section");
    const header = element("div", undefined, "task-head");
    header.append(element("h2", group.name));
    if (peers.length) header.append(button("发起活动", () => newActivity(group, peers), "primary"));
    block.append(header);
    if (!activities.length) block.append(empty(peers.length ? "还没有你参与的活动。" : "等另一位成员加入后，即可发起活动。"));
    for (const a of activities) block.append(row(a.title, a.day + " · 与 " + a.partner +
      (a.expired ? " · 已结束" : ""), button("查看活动", () => openActivity(group, a.id))));
    fragment.append(block);
  }
  return fragment;
}
