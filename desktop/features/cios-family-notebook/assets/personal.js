"use strict";

const libraryKind = {knowledge: "知识", memory: "记忆"};
const reminderState = {draft: "待确认", active: "已启用", paused: "已暂停", revoked: "已撤回",
  exhausted: "次数已用完", expired: "已到期", task_done: "待办已完成"};
const ownPath = (part) => "/api/spaces/" + space + "/" + part;
const localTime = (value) => new Date(value).toLocaleString("zh-CN", {hour12: false});

function librarySaveButtons(via, source) {
  const controls = element("div", undefined, "actions");
  for (const [kind, label] of Object.entries(libraryKind)) {
    controls.append(button("存为" + label, async () => {
      try {
        await api(ownPath("library"), {kind, via, source});
      } catch (err) {
        if (err.status !== 404) throw err;
        dialog.close();
        await show(current, "来源已失效。");
        return;
      }
      dialog.close();
      await show("library", "已存为私人" + label + "。");
    }));
  }
  return controls;
}

function confirmForget(title, message, path, view) {
  modal(title, form("确认移除", async () => {
    await api(path + "/forget", {});
    dialog.close();
    await show(view, "已移除。");
  }, element("p", message)));
}

async function libraryView() {
  const block = section("已保存的条目");
  const query = element("input");
  query.type = "search";
  query.required = true;
  query.maxLength = 128;
  const list = element("div");
  let revision = 0;
  async function populate(term) {
    const token = ++revision;
    list.replaceChildren();
    const base = ownPath("library");
    const entries = term ? (await api(base + "/search", {query: term})).results : (await api(base)).entries;
    const rows = document.createDocumentFragment();
    for (let entry of entries) {
      const path = base + "/" + entry.id;
      if (!term) {
        try { entry = await api(path); }
        catch (err) { if (err.status === 404) continue; throw err; }
      }
      const title = noteTitle(term ? entry.excerpt : entry.text);
      const detail = [libraryKind[entry.kind], entry.via === "grant" ? "来自分享" : "私人笔记"];
      if (entry.expires) detail.push("有效至 " + localTime(entry.expires));
      const open = button("阅读原文", async () => {
        const version = generation;
        try {
          const result = await api(path);
          if (version === generation && !viewHost.hidden) modal("资料原文", element("p", result.text, "read"), "shared");
        } catch (err) {
          if (err.status !== 404) throw err;
          if (version === generation) await show("library", "来源已失效。");
        }
      });
      const controls = element("div", undefined, "actions");
      controls.append(open, button("移除引用", () => confirmForget("移除资料引用",
        "从个人资料库移除《" + title + "》，原笔记保留。", path, "library")));
      rows.append(row(title, detail.join(" · "), controls));
    }
    if (!rows.childNodes.length) rows.append(empty(term ? "没有匹配的条目。" : "还没有保存知识或记忆。"));
    if (token === revision) list.replaceChildren(rows);
  }
  block.append(form("搜索资料", () => populate(query.value.trim()), field("搜索原文", query)), list);
  await populate("");
  return block;
}

function newPersonalTask() {
  const title = element("input");
  title.maxLength = 200;
  title.required = true;
  modal("新建个人待办", form("保存待办", async () => {
    if (!title.value.trim()) throw Error("请填写待办名称。");
    await api(ownPath("tasks"), {title: title.value.trim()});
    dialog.close();
    await show("personal", "待办已保存。");
  }, field("待办名称", title)));
  title.focus();
}

function localDateInput(time) {
  const input = element("input");
  input.type = "datetime-local";
  input.required = true;
  input.value = new Date(time.getTime() - time.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  return input;
}

function numberInput(max, value) {
  const input = element("input");
  Object.assign(input, {type: "number", required: true, min: "1", max: String(max), value: String(value)});
  return input;
}

function draftReminder(task) {
  const now = new Date();
  const first = localDateInput(now), end = localDateInput(new Date(now.getTime() + 86400000));
  const interval = numberInput(43200, 60), budget = numberInput(100, 1);
  const requestId = crypto.randomUUID();
  modal("为待办设置提醒", form("保存草案", async () => {
    const start = new Date(first.value), until = new Date(end.value);
    if (!(until > start && until > new Date())) throw Error("截止时间须晚于现在和首次提醒时间。");
    await api(ownPath("tasks/" + task.id + "/reminders"), {requestId, firstAt: start.toISOString(),
      expiresAt: until.toISOString(), intervalMinutes: interval.value, maxRuns: budget.value});
    dialog.close();
    await show("personal", "草案已保存。请核对提醒范围后确认启用。");
  }, element("p", task.title), field("首次提醒（本机时间）", first), field("截止时间（本机时间）", end),
  field("间隔分钟", interval), field("最多投递次数", budget)));
}

function reminderRow(plan) {
  const controls = element("div", undefined, "actions");
  const transitions = {draft: ["确认启用", "confirm"], active: ["暂停", "pause"], paused: ["恢复提醒", "resume"]};
  const path = ownPath("reminders/" + plan.id);
  async function change(action) {
    let message = "提醒计划已更新。";
    try { await api(path + "/" + action, action === "revoke" ? {} : {revision: plan.revision}); }
    catch (err) {
      if (err.status !== 409 && err.status !== 404) throw err;
      message = "提醒状态已变化，请核对当前计划。";
    }
    if (dialog.open) dialog.close();
    await show("personal", message);
  }
  const scope = "仅投递至我的站内收件箱 · " + localTime(plan.firstAt) + " 至 " + localTime(plan.expiresAt)
    + " · 每 " + plan.intervalMinutes + " 分钟 · 已投递 " + plan.used + "/" + plan.maxRuns + " 次";
  if (transitions[plan.state]) {
    const [label, action] = transitions[plan.state];
    controls.append(button(label, () => change(action)), button("撤回计划", () =>
      modal("撤回提醒计划", form("确认撤回", () => change("revoke"), element("p", plan.title + " · 已投递的提醒将保留。")))));
  }
  return row(plan.title, reminderState[plan.state] + " · " + scope, controls);
}

async function personalView() {
  const [{tasks}, {reminders}, {notices}] = await Promise.all(
    ["tasks", "reminders", "reminders/inbox"].map(part => api(ownPath(part))));
  const todo = section("我的待办"), plans = section("提醒计划"), inbox = section("站内收件箱");
  for (const task of tasks) {
    const path = ownPath("tasks/" + task.id);
    const controls = element("div", undefined, "actions");
    if (!task.done) controls.append(button("设置提醒", () => draftReminder(task)), button("标记完成", async () => {
      await api(path + "/complete", {});
      await show("personal", "待办已完成。");
    }));
    controls.append(button("移除待办", () => confirmForget("移除待办",
      "《" + task.title + "》及其提醒计划和收件记录将一并移除。", path, "personal")));
    todo.append(row(task.title, task.done ? "已完成" : "待处理", controls));
  }
  if (!tasks.length) todo.append(empty("还没有个人待办。"));
  for (const plan of reminders) plans.append(reminderRow(plan));
  if (!reminders.length) plans.append(empty("可为待处理的待办设置提醒。"));
  inbox.append(button("刷新收件箱", () => show("personal")));
  for (const notice of notices) inbox.append(row(notice.title, localTime(notice.issuedAt) + " 收到"));
  if (!notices.length) inbox.append(empty("还没有收到提醒。"));
  const fragment = document.createDocumentFragment();
  fragment.append(todo, plans, inbox);
  return fragment;
}
