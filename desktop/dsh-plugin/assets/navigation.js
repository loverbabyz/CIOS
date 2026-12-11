"use strict";

const pages = new Map();
const details = new Map();
const viewActions = new Map();
const isId = value => /^[a-f0-9-]{36}$/.test(value);
const metricLabels = {value: "结果", eventCount: "事件数", sessionCount: "会话数"};
const own = part => "/api/spaces/" + space + "/" + part;
let renderId = 0;
const revision = () => renderId;
const route = () => viewHost.route || (pages.has("goals") ? "goals" : pages.keys().next().value || "");
const localDate = date => new Date(date).toLocaleString("zh-CN", {hour12: false});
const input = (max) => Object.assign(element("input"), {required: true, maxLength: max});
const actions = (...nodes) => {
  const result = element("div", undefined, "actions");
  result.append(...nodes);
  return result;
};

function proofText(p) {
  const metrics = Object.entries(p.metrics).map(([key, value]) => metricLabels[key] + " " + value);
  return [p.component + " " + p.version, ...metrics, localDate(p.finishedAt)].join(" · ");
}
function navigate(key) {
  if (viewHost.route === key) return draw();
  viewHost.setRoute(key);
}
async function finish(key, message) {
  if (dialog.open) dialog.close();
  viewHost.setRoute(key, true);
  await draw(message);
}
function privateInputForm(saved, ...instructions) {
  const body = Object.assign(element("textarea"), {required: true, maxLength: 2000});
  return form("保存到我的空间", async () => {
    const text = body.value;
    if (!text.trim()) throw Error("请输入资料内容。");
    const {id} = await api(resources(), {text});
    if (dialog.open && body.isConnected) await saved({id, text, name: noteTitle(text)});
  }, ...instructions, field("私人输入（请使用合成资料）", body));
}
async function savedInputs() {
  const {ids} = await api(resources());
  const entries = [];
  for (const id of ids) {
    const r = await api(resources() + "/" + id);
    entries.push({id, text: r.text, name: noteTitle(r.text)});
  }
  return entries;
}

function pageLinks(id, label) {
  return pages.has(id) ? [button(label, () => { if (dialog.open) dialog.close(); navigate(id); })] : [];
}

async function draw(message = "") {
  if (viewHost.route === "models") {
    viewHost.setRoute("desk", true);
    message = "模型配置已移至 CIOS 基座的「设置 → 模型」。";
  }
  if (viewHost.route === "desk" && !pages.has("desk") && pages.size) {
    viewHost.setRoute(pages.keys().next().value, true);
  }
  const ticket = ++renderId, key = route(), parts = key.split("/");
  const visible = new Map();
  for (const [id, page] of pages) {
    if (page.visible) {
      try { if (!await page.visible()) continue; }
      catch { continue; } // An unavailable optional service must not block the workspace.
    }
    visible.set(id, page);
  }
  if (ticket !== renderId) return;
  if (parts[0] === "chat" && viewHost.data.nativeChat) {
    $("#notice").textContent = "正在打开桌面原生对话…";
    return;
  }
  const detail = details.get(parts[0]);
  const routeView = detail?.validate(parts) ? detail : null;
  const view = routeView || visible.get(key);
  const tab = routeView ? routeView.tab : key;
  $("#notice").textContent = message;
  $("#title").textContent = view?.title || view?.label || "协作工作台";
  $("#description").textContent = view?.description || "";
  $("#content").replaceChildren();
  $("nav").replaceChildren(...Array.from(visible, ([id, {label}]) => {
    const node = button(label, () => navigate(id), "");
    if (id === tab) node.setAttribute("aria-current", "page");
    return node;
  }));
  $("#action").replaceChildren(...(view ? [view.action ? view.action() :
    button(view.refresh || "刷新页面", () => draw())] : []));
  if (!view) {
    $("#content").append(empty(pages.size ? "此功能尚未启用。请选择已启用的页面，或在桌面插件中启用所需功能。" :
      "尚无已启用的工作台功能。请在桌面插件中启用所需功能。"));
    return;
  }
  try {
    const body = await view.render(parts, ticket, visible);
    if (ticket === renderId) $("#content").replaceChildren(body);
  } catch (err) { if (ticket === renderId) announce(err.message); }
}
async function startWorkbench() {
  if (!await startSession()) return;
  viewHost.onRoute(() => { if (dialog.open) dialog.close(); draw(); });
  viewHost.onVisibility(() => {
    if (viewHost.hidden) {
      ++renderId;
      if (dialog.open) dialog.close();
      $("#content").replaceChildren();
    } else draw();
  });
  await draw();
}
