"use strict";

// Trusted plugin markup contains only structural elements. Session values are assigned as text.
window.ciosMountAccount = async function mountAccount({domain, view, features, session}) {
  const username = session.username || "";
  const workbench = view === "workbench";
  const title = workbench ? (domain === "enterprise" ? "企业域" : "个人域") + " · 协作工作台" : "家庭手记";
  document.title = title + " · CIOS";
  document.documentElement.classList.toggle("cios-workbench", workbench);
  document.body.dataset.user = username;
  document.body.dataset.domain = domain === "enterprise" ? "enterprise" : "local";
  if (session.modelBridge) document.body.dataset.modelBridge = "1";
  if (session.nativeChat) document.body.dataset.nativeChat = "1";
  const header = document.createElement("header");
  header.className = "mast";
  header.innerHTML = `<div class="mast-inner"><div class="brand"><i class="mark" aria-hidden="true"></i>
    <strong>CIOS</strong><span class="divider"></span><span class="domain-title"></span></div>
    <div class="account"><span class="dot"></span><span class="user"></span></div></div>`;
  header.querySelector(".domain-title").textContent = title;
  header.querySelector(".user").textContent = username || "本机空间";
  document.body.replaceChildren(header);
  if (!username) {
    const login = document.createElement("main");
    login.className = "login";
    login.innerHTML = `<section class="login-form"><h1>登录你的空间</h1>
      <p class="intro"></p><form id="login" method="dialog">
        <label>用户名<input name="username" required autocomplete="username" autocapitalize="none" spellcheck="false" maxlength="150"></label>
        <label>密码<input name="password" type="password" required autocomplete="current-password"></label>
        <button type="submit" class="primary wide" disabled>登录</button>
      </form><p class="feedback" role="status" id="notice"></p>
      <p class="hint login-help">两人同时试用时，请使用两个独立的浏览器个人资料。</p></section>`;
    login.querySelector(".intro").textContent = workbench ?
      "登录本域账号，查看参与的目标和获准使用的能力。" : "在这里写私人笔记，把选中的一页分享给家人。";
    if (!workbench) {
      const cover = document.createElement("div");
      cover.className = "cover";
      cover.setAttribute("aria-hidden", "true");
      cover.innerHTML = '<div class="book"><div class="binding"></div><div class="foil"><span>CIOS</span><b>家庭<br>手记</b><i></i></div><span class="ribbon"></span></div>';
      login.prepend(cover);
    }
    document.body.append(login);
    return;
  }
  const account = header.querySelector(".account");
  if (domain === "family" && (!workbench || features.includes("cios-family-notebook"))) {
    const link = document.createElement("a");
    link.href = workbench ? "/" : "/workbench/#desk";
    link.textContent = workbench ? "家庭手记" : "协作工作台";
    account.prepend(link);
  }
  const identity = document.createElement("button");
  Object.assign(identity, {id: "identity", type: "button", disabled: true, className: "link", textContent: "身份与权限"});
  account.append(identity);
  const logout = document.createElement("button");
  Object.assign(logout, {id: "logout", type: "button", disabled: true, className: "link", textContent: "退出"});
  account.append(logout);
  const content = document.createElement("template");
  content.innerHTML = `<div class="workspace"><aside><nav aria-label="空间导航"></nav></aside>
    <main class="desk" id="desk"><div class="page-head"><div><h1 id="title"></h1>
    <p class="intro" id="description"></p></div><div id="action"></div></div>
    <p class="feedback" role="status" id="notice"></p><div id="content" aria-live="polite"></div></main></div>
    <dialog aria-labelledby="dialog-title"><div class="dialog-head"><h2 id="dialog-title"></h2>
    <button id="close" class="icon-btn" aria-label="关闭">×</button></div>
    <div id="dialog-body"></div><p class="feedback" role="status" id="dialog-notice"></p></dialog>`;
  document.body.append(content.content);
};
