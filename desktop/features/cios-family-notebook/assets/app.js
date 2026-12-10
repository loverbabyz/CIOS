"use strict";
let current = "notes";
let generation = 0;

function writeNote() {
  const text = element("textarea");
  text.required = true;
  text.maxLength = 2000;
  text.placeholder = "第一行写标题，下一行写正文。";
  const editor = form("保存私人笔记", async () => {
    if (!text.value.trim()) throw Error("请先写下笔记内容。");
    await api(resources(), {text: text.value});
    dialog.close();
    await show("notes", "私人笔记已保存。");
  }, field("笔记内容", text));
  modal("写笔记", editor);
  text.focus();
}
async function shareNote(id) {
  const all = await groups();
  const family = select("选择家庭", all);
  const recipient = select("先选择家庭", []);
  let version = 0;
  async function loadMembers() {
    const token = ++version;
    recipient.replaceChildren(new Option("选择接收人", ""));
    if (!family.value) return;
    const group = all.find((g) => g.id === family.value);
    const {members} = await api(groupPath(group) + "/members");
    if (token !== version) return;
    for (const m of members.filter((m) => m.accepted && m.id !== group.membership))
      recipient.add(new Option(m.username, m.id));
    if (recipient.options.length === 1) recipient.options[0].text = "请先邀请成员并等对方接受";
  }
  family.addEventListener("change", () => loadMembers().catch((e) => announce(e.message)));
  const share = form("确认只读分享", async () => {
    await api("/api/groups/" + family.value + "/grants", {resource: id, recipient: recipient.value});
    dialog.close();
    await show("shares", "只读分享已生效。");
  }, field("家庭", family), field("接收人", recipient),
  element("p", "接收人可在 30 天内阅读这条笔记，你可以提前撤销。", "hint"));
  if (all.length === 1) { family.value = all[0].id; await loadMembers(); }
  if (!all.length) {
    const block = element("div");
    block.append(empty("先创建或加入一个家庭，再选择接收人。"),
      button("去成员与邀请", async () => { dialog.close(); await show("family"); }));
    modal("只读分享", block);
  } else modal("只读分享", share);
}
async function notes() {
  const ids = (await api(resources())).ids;
  if (!ids.length) return empty("还没有私人笔记。点「写笔记」保存第一条。");
  const grid = element("div", undefined, "notes");
  for (const id of ids) {
    const {text} = await api(resources() + "/" + id);
    const card = button("", async () => {
      const item = await api(resources() + "/" + id);
      const detail = element("div");
      detail.append(element("p", item.text, "read"), button("分享这条笔记", () => shareNote(id), "primary"));
      detail.append(librarySaveButtons("resource", id));
      detail.append(button("删除原笔记", () => modal("删除原笔记", form("确认删除原笔记", async () => {
        await api(resources() + "/" + id + "/delete", {});
        dialog.close();
        await show("notes", "原笔记已删除。");
      }, element("p", "将删除《" + noteTitle(item.text) + "》及依赖它的组件产物，并撤销相关分享和资料引用。此操作无法撤回。")))));
      modal("私人笔记", detail);
    }, "note");
    card.append(element("strong", noteTitle(text)));
    const preview = text.trim().split(/\r?\n/).slice(1).join(" ").trim();
    if (preview) card.append(element("small", preview.slice(0, 78)));
    grid.append(card);
  }
  return grid;
}

async function shares() {
  const received = section("收到的分享"), sent = section("我分享的");
  for (const g of await groups()) {
    const path = groupPath(g);
    const [{members}, {grants}] = await Promise.all([api(path + "/members"), api(path + "/grants")]);
    const names = new Map(members.map((m) => [m.id, m.username]));
    for (const grant of grants) {
      const url = path + "/grants/" + grant.id;
      let item;
      try { item = await api(url); }
      catch (err) { if (err.status === 404) continue; throw err; }
      const own = grant.issuer === g.membership;
      const summary = g.name + " · " + (own ? "分享给 " + names.get(grant.recipient) : "来自 " + names.get(grant.issuer));
      const open = button("阅读", async () => {
        try {
          const {text} = await api(url);
          const detail = element("div");
          detail.append(element("p", text, "read"));
          if (!own) detail.append(librarySaveButtons("grant", grant.id));
          modal("只读笔记", detail, "shared");
        } catch (err) {
          if (err.status === 404) await show("shares", err.message);
          else throw err;
        }
      });
      if (own) {
        const revoke = button("撤销分享", async () => {
          const block = element("div");
          block.append(element("p", "撤销后，" + names.get(grant.recipient) + " 将无法再次打开《" + noteTitle(item.text) + "》。"),
            button("确认撤销", async () => {
              await api(url + "/revoke", {});
              dialog.close();
              await show("shares", "分享已撤销。");
            }, "primary"));
          modal("撤销这条分享？", block);
        });
        const controls = element("div", undefined, "actions");
        controls.append(open, revoke);
        sent.append(row(noteTitle(item.text), summary, controls));
      } else received.append(row(noteTitle(item.text), summary, open));
    }
  }
  if (received.children.length === 1) received.append(empty("目前没有收到的分享。"));
  if (sent.children.length === 1) sent.append(empty("你目前没有对外分享的笔记。"));
  const fragment = document.createDocumentFragment();
  fragment.append(received, sent);
  return fragment;
}

function createFamily() {
  const name = element("input");
  name.required = true;
  name.maxLength = 100;
  modal("创建家庭", form("创建家庭", async () => {
    await api("/api/groups", {name: name.value.trim()});
    dialog.close();
    await show("family", "家庭已创建，可邀请成员加入。");
  }, field("家庭名称", name)));
}
function inviteMember(group) {
  const address = element("input");
  address.required = true;
  address.maxLength = 36;
  modal("邀请成员", form("发送邀请", async () => {
    await api(groupPath(group) + "/members", {address: address.value.trim()});
    dialog.close();
    await show("family", "邀请已处理，请对方查看「成员与邀请」。");
  }, field("对方的邀请地址", address)));
}
async function family() {
  const fragment = document.createDocumentFragment();
  const address = element("input");
  address.readOnly = true;
  address.value = space;
  address.addEventListener("focus", () => address.select());
  const mine = section("我的邀请地址");
  mine.append(field("将地址交给邀请你的家庭创建者", address));
  fragment.append(mine);
  const {invitations} = await api("/api/invitations");
  if (invitations.length) {
    const pending = section("待接受的邀请");
    for (const invite of invitations) pending.append(row(invite.name, "邀请人 " + invite.inviter,
      button("接受邀请", async () => {
        await api("/api/groups/" + invite.group + "/members/" + invite.membership + "/accept", {});
        await show("family", "已加入家庭。");
      })));
    fragment.append(pending);
  }
  const families = await groups();
  if (!families.length) fragment.append(empty("还没有加入家庭。你可以创建家庭，或把上方地址交给家人。"));
  for (const group of families) {
    const members = section(group.name);
    const roster = (await api(groupPath(group) + "/members")).members;
    for (const m of roster) members.append(row(m.username, m.accepted ? "已加入" : "等待接受"));
    if (group.isOwner) members.append(button("邀请成员", () => inviteMember(group)));
    fragment.append(members);
  }
  return fragment;
}
const taskStates = {open: "待分配", offered: "待接手", accepted: "进行中", done: "已完成", archived: "已归档"};

function newFamilyTask(group) {
  const title = element("input");
  title.required = true;
  title.maxLength = 200;
  const requestId = crypto.randomUUID();
  modal("新建家庭任务", form("创建任务", async () => {
    const value = title.value.trim();
    if (!value) throw Error("请填写任务名称。");
    let message = "任务已创建，可选择承办人。";
    try {
      await api(groupPath(group) + "/tasks", {title: value, requestId});
    } catch (err) {
      if (err.status !== 409) throw err;
      message = "先前提交的任务已保存，请在列表中查看。";
    }
    dialog.close();
    await show("tasks", message);
  }, field("任务名称", title)));
  title.focus();
}

async function changeTask(group, task, action, extra = {}) {
  let message;
  try {
    await api(groupPath(group) + "/tasks/" + task.id + "/" + action,
      {revision: task.revision, ...extra});
    message = {assign: "已交给所选成员，等待接手。", accept: "已接手任务。", complete: "任务已完成。",
      return: "任务已回到待分配列表。", archive: "任务已归档。"}[action];
  } catch (err) {
    if (err.status !== 404 && err.status !== 409 && err.status !== 403) throw err;
    message = "任务状态或成员权限已变化，请按最新列表操作。";
  }
  if (current !== "tasks") return;
  if (dialog.open) dialog.close();
  await show("tasks", message);
}

function assignTask(group, task, members) {
  const person = select("选择承办人", members.filter(m => m.accepted)
    .map(m => ({id: m.id, name: m.username})));
  modal("分配任务", form("确认分配", () => changeTask(group, task, "assign", {member: person.value}),
    element("p", task.title, "task-name"), field("承办人", person)));
}

function taskRow(group, task, members) {
  const controls = element("div", undefined, "actions");
  const mine = task.assignee === group.membership;
  const active = task.state === "offered" || task.state === "accepted";
  if (group.isOwner && task.state === "open") {
    controls.append(button("分配", () => assignTask(group, task, members)));
  }
  if (mine && task.state === "offered") {
    controls.append(button("接手", () => changeTask(group, task, "accept"), "primary"));
  }
  if (mine && task.state === "accepted") {
    controls.append(button("标记完成", () => changeTask(group, task, "complete"), "primary"));
  }
  if (active && (mine || group.isOwner)) {
    controls.append(button(mine ? "交回" : "收回", () => changeTask(group, task, "return")));
  }
  if (group.isOwner && task.state === "done") {
    controls.append(button("归档", () => modal("归档已完成的任务", form("确认归档",
      () => changeTask(group, task, "archive"),
      element("p", "归档《" + task.title + "》后，仅家庭创建者可以查看。", "task-name")))));
  }
  const member = members.find(m => m.id === task.assignee);
  const caption = task.assignee ? "承办人 · " + (member?.username || "已离开的成员") : "";
  const item = row(task.title, caption, controls);
  item.classList.add("task-row");
  const state = element("span", taskStates[task.state], "task-state");
  state.dataset.state = task.state;
  item.firstElementChild.prepend(state);
  return item;
}

async function familyTasks() {
  const families = await groups();
  if (!families.length) {
    const block = empty("先创建或加入一个家庭，再交接任务。");
    block.append(" ", button("成员与邀请", () => show("family"), "link"));
    return block;
  }
  const fragment = document.createDocumentFragment();
  for (const group of families) {
    const path = groupPath(group);
    const [{tasks}, {members}] = await Promise.all([api(path + "/tasks"), api(path + "/members")]);
    const block = element("section", undefined, "section");
    const heading = element("div", undefined, "task-head");
    heading.append(element("h2", group.name));
    if (group.isOwner) heading.append(button("新建任务", () => newFamilyTask(group), "primary"));
    block.append(heading);
    const archive = element("details", undefined, "task-archive");
    const archived = tasks.filter(t => t.state === "archived").length;
    if (archived) archive.append(element("summary", "已归档（" + archived + "）"));
    if (tasks.length === archived) {
      block.append(empty(group.isOwner ? "目前没有待处理或待归档的任务。" : "目前没有分配给你的任务。"));
    }
    for (const task of tasks) {
      (task.state === "archived" ? archive : block).append(taskRow(group, task, members));
    }
    if (archived) block.append(archive);
    fragment.append(block);
  }
  return fragment;
}
const views = {
  notes: ["私人笔记", "新笔记默认仅自己可见。", notes, "＋ 写笔记", writeNote],
  library: ["个人资料库", "从私人笔记或收到的分享中保存知识与记忆。", libraryView, "查看全部", () => show("library")],
  personal: ["个人待办", "管理自己的待办、提醒计划和站内收件箱。", personalView, "新建待办", newPersonalTask],
  shares: ["家庭共享", "查看仍然有效的只读分享。", shares, "刷新共享", () => show("shares")],
  tasks: ["家庭任务", "创建者分配任务，承办人可以接手、交回或完成。", familyTasks, "刷新任务", () => show("tasks")],
  availability: ["活动时段", "选择一位家人，只用双方愿意提供的时段安排活动。", availabilityView, "刷新活动", () => show("availability")],
  family: ["成员与邀请", "通过邀请加入家庭，再选择要分享的内容。", family, "创建家庭", createFamily],
};
async function show(view, notice = "") {
  current = view;
  const hash = ["tasks", "availability", "library", "personal"].includes(view) ? "#" + view : "";
  if (location.hash !== hash) history.replaceState(null, "", location.pathname + hash);
  const version = ++generation;
  const [title, description, render, action, callback] = views[view];
  document.querySelectorAll("[data-view]").forEach((tab) => {
    if (tab.dataset.view === view) tab.setAttribute("aria-current", "page");
    else tab.removeAttribute("aria-current");
  });
  $("#title").textContent = title;
  $("#description").textContent = description;
  $("#action").replaceChildren(button(action, callback, ["shares", "tasks", "availability"].includes(view) ? "secondary" : "primary"));
  $("#notice").textContent = notice;
  $("#content").replaceChildren();
  try {
    const body = await render();
    if (version === generation) $("#content").replaceChildren(body);
  } catch (err) { if (version === generation) announce(err.message); }
}
async function start() {
  if (!await startSession()) return;
  const icons = {notes: "▤", library: "▥", personal: "✓", shares: "⇄", tasks: "☑", availability: "◷", family: "⌂"};
  $("nav").replaceChildren(...Object.entries(views).map(([view, [title]]) => {
    const tab = button(title, () => show(view), "");
    tab.dataset.view = view;
    const icon = element("span", icons[view]);
    icon.setAttribute("aria-hidden", "true");
    tab.prepend(icon);
    return tab;
  }));
  const linkedView = () => (["#tasks", "#availability", "#library", "#personal"].includes(location.hash) ? location.hash.slice(1) : "notes");
  window.addEventListener("hashchange", () => { if (dialog.open) dialog.close(); show(linkedView()); });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden && dialog.open && ["shared", "availability"].includes(dialog.dataset.kind)) dialog.close();
    if (!document.hidden && !dialog.open && ["shares", "family", "tasks", "availability", "library", "personal"].includes(current)) show(current);
  });
  await show(linkedView());
}
start().catch((err) => announce(err.message));
