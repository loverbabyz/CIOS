"use strict";

const username = document.body.dataset.user;
const channel = typeof BroadcastChannel === "function" ? new BroadcastChannel("cios-family-session") : null;
let csrf = "";
let space = "";

const viewHost = {
  data: document.body.dataset,
  root: document,
  get hidden() { return document.hidden; },
  get route() { return location.hash.slice(1); },
  setRoute(value, silent = false) {
    if (silent) history.replaceState(null, "", location.pathname + (value ? "#" + value : ""));
    else location.hash = value;
  },
  onRoute: fn => window.addEventListener("hashchange", fn),
  onVisibility: fn => document.addEventListener("visibilitychange", fn),
  later: (fn, timeout) => setTimeout(fn, timeout),
  openChat: id => { location.hash = "chat/" + id; }
};
const {$, dialog, element, announce, guarded, button, field, select, form, modal, row, section, empty, groups, groupPath, resources, noteTitle} =
  createViewControls(document, api, () => space);

async function api(path, body) {
  const options = {credentials: "same-origin", cache: "no-store", mode: "same-origin"};
  if (body !== undefined) {
    if (!csrf || path === "/api/login") csrf = (await api("/api/session")).csrfToken;
    // Keep the Origin of this local POST while retaining the document's no-referrer policy for links.
    Object.assign(options, {method: "POST", referrerPolicy: "same-origin", headers: {"Content-Type": "application/json",
      "X-CSRFToken": csrf}, body: JSON.stringify(body)});
  }
  let response;
  try { response = await fetch(path, options); }
  catch { throw Error("未能连接本机服务，请确认启动终端仍然开着。"); }
  if (!response.ok) {
    if (response.status === 401 && username) location.reload();
    const errors = {400: "输入内容无效，请检查后重试。", 401: "用户名或密码不正确。",
      403: path === "/api/login" ? "登录安全校验未通过。请用浏览器直接打开启动终端显示的完整地址，允许该站点保存 Cookie 后重试。" :
        "操作未获允许，请刷新页面后重试。", 404: "内容不可用，共享可能已被撤销。",
      409: /\/(plans|diagnoses|capabilities)\//.test(path) && document.body.dataset.modelBridge ?
        "状态已变化，请刷新工作台。如果刚调整了 DSH 默认模型，请在工作台首页的「协作模型授权」确认新提供方后重新发起。" :
        "状态已变化，请刷新后按最新状态操作。", 503: "模型暂不可用或输出不完整。请核对本机模型安装，使用桌面提供方时请在基座的「设置 → 模型」检查配置。", 429: "正在运行的任务较多，请稍后重试。"};
    const error = Error(errors[response.status] || "操作未完成，请刷新页面后重试。");
    error.status = response.status;
    throw error;
  }
  return response.json();
}
function changedAccount() {
  channel?.postMessage("changed");
  location.reload();
}
if (channel) channel.onmessage = () => location.reload();
window.addEventListener("pageshow", (e) => { if (e.persisted) location.reload(); });

async function showIdentity() {
  const identity = await api("/api/identity");
  const rights = {"space.create": "创建协作空间", "private.read": "读取本人资料", "private.write": "保存本人资料",
    "members.read": "查看空间成员", "members.invite": "邀请空间成员", "roles.assign": "分配空间角色",
    "missions.create": "发起协作目标", "agents.read": "查看 Agent 插件", "agents.manage": "管理 Agent 插件"};
  const roleNames = {owner: "空间创建者", "agent-manager": "Agent 管理员", member: "空间成员"};
  const permissions = list => list.map(key => rights[key] || key).join("、");
  const body = element("div");
  const domain = identity.domain === "enterprise" ? "企业域" : "家庭域";
  body.append(row(identity.username + " · " + domain, identity.roles.map(role => role.label).join("、")),
    row("账户权限", permissions(identity.permissions)));
  const spaces = section("协作空间");
  for (const item of identity.spaces) spaces.append(row(item.name + " · " + (roleNames[item.role] || item.role), permissions(item.permissions)));
  if (!identity.spaces.length) spaces.append(empty("尚未加入协作空间。"));
  const tools = section("可调用组件");
  for (const tool of identity.tools) tools.append(row(tool.name, tool.version));
  if (!identity.tools.length) tools.append(empty("当前账户还没有组件调用许可。"));
  body.append(spaces, tools);
  modal("身份与权限", body);
}

let changingSession, switchingAccount = false;
async function changeSession(path, data) {
  if (switchingAccount || changingSession) return;
  changingSession = api(path, data);
  try {
    await changingSession;
    if (!switchingAccount) changedAccount();
  } finally { changingSession = null; }
}
// The desktop waits for an in-flight sign-in before revoking the old session.
if (window.ciosMountAccount) window.ciosPrepareAccountSwitch = async () => {
  switchingAccount = true;
  try { await changingSession; } catch { /* a rejected sign-in still leaves a session to check */ }
  return () => { switchingAccount = false; };
};

async function bindSession() {
  if (!username) {
    $("#login").addEventListener("submit", guarded(async (event) => {
      const data = new FormData(event.currentTarget);
      await changeSession("/api/login", {username: data.get("username"), password: data.get("password")});
    }));
    $("#login button[type=submit]").disabled = false;
    return false;
  }
  $("#logout").addEventListener("click", guarded(() => changeSession("/api/logout", {})));
  $("#logout").disabled = false;
  if ($("#identity")) {
    $("#identity").addEventListener("click", guarded(showIdentity));
    $("#identity").disabled = false;
  }
  $("#close").addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => $("#dialog-body").replaceChildren());
  space = (await api("/api/me")).space;
  return true;
}

let accountReady;
function startSession() {
  accountReady ??= bindSession();
  return accountReady;
}
if (window.ciosMountAccount) startSession().catch(error => announce(error.message));
