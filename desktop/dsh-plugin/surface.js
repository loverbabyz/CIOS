// One authenticated surface owns its nodes, routes, listeners and pending renders.
function mountNativeSurface(host, {domain, session, request, features, openChat, onLogout, onIdentity}) {
  const shadow = host.shadowRoot || host.attachShadow({mode: "open"});
  const sheet = new CSSStyleSheet();
  sheet.replaceSync(nativeSurfaceStyles);
  shadow.adoptedStyleSheets = [sheet];
  host.dataset.ciosSurface = "";
  host.dataset.domain = domain;
  host.dataset.user = session.username;
  const ordered = [...features].sort((a, b) => a.order - b.order || a.id.localeCompare(b.id));
  let stopView;

  function mountView(mode) {
    stopView?.();
    const root = document.createElement("section");
    root.className = "cios-viewport";
    root.innerHTML = `<header class="mast"><div class="mast-inner"><div class="brand">
      <strong>CIOS</strong><span class="divider"></span><span data-title></span></div>
      <div class="account"><span data-user></span>
      <button class="link" type="button" id="identity">身份与权限</button>
      <button class="link" type="button" id="logout">切换账号</button></div></div></header>
      <div class="workspace"><aside><nav aria-label="空间导航"></nav></aside>
      <main class="desk" id="desk"><div class="page-head"><div><h1 id="title"></h1>
      <p class="intro" id="description"></p></div><div id="action"></div></div>
      <p class="feedback" role="status" id="notice"></p><div id="content" aria-live="polite"></div></main></div>
      <dialog aria-labelledby="dialog-title"><div class="dialog-head"><h2 id="dialog-title"></h2>
      <button id="close" type="button" class="icon-btn" aria-label="关闭">×</button></div>
      <div id="dialog-body"></div><p class="feedback" role="status" id="dialog-notice"></p></dialog>`;
    shadow.replaceChildren(root);
    host.dataset.view = mode;
    host.dataset.route = mode === "family" ? "notes" : "desk";
    root.querySelector("[data-title]").textContent = mode === "family" ? "家庭手记" :
      (domain === "enterprise" ? "企业域" : "家庭域") + " · 协作工作台";
    root.querySelector("[data-user]").textContent = session.username;

    const controller = new AbortController();
    const {signal} = controller;
    const timers = new Set(), routes = new EventTarget();
    const active = () => !signal.aborted;
    const api = async (path, body) => {
      if (!active()) throw Error("账户面板已关闭。");
      const response = await request(path, body);
      if (!active()) throw Error("账户面板已关闭。");
      return response;
    };
    let space = "";
    const controls = createViewControls(root, api, () => space, active);
    const {dialog, $, guarded, announce, button} = controls;
    const data = {domain, nativeChat: session.nativeChat, modelBridge: session.modelBridge};
    const viewHost = {
      root, data, native: true,
      get route() { return host.dataset.route; },
      get hidden() { return !active() || document.hidden; },
      setRoute(route, silent = false) {
        if (!active() || host.dataset.route === route) return;
        host.dataset.route = route;
        if (!silent) routes.dispatchEvent(new Event("change"));
      },
      onRoute: fn => routes.addEventListener("change", fn, {signal}),
      onVisibility: fn => document.addEventListener("visibilitychange", fn, {signal}),
      openChat: id => active() && openChat(id),
      later(fn, delay) {
        if (!active()) return;
        const id = setTimeout(() => { timers.delete(id); if (active()) fn(); }, delay);
        timers.add(id);
      }
    };
    stopView = () => {
      controller.abort();
      for (const id of timers) clearTimeout(id);
      if (dialog.open) dialog.close();
      root.remove();
    };
    $("#close").addEventListener("click", () => dialog.close(), {signal});
    dialog.addEventListener("close", () => $("#dialog-body").replaceChildren(), {signal});
    $("#logout").addEventListener("click", guarded(onLogout), {signal});
    $("#identity").addEventListener("click", guarded(onIdentity), {signal});
    if (domain === "family" && ordered.some(feature => typeof feature.family === "function")) {
      const family = mode === "family";
      $(".account").prepend(button(family ? "协作工作台" : "家庭手记", () => mountView(family ? "workbench" : "family"), "link"));
    }

    async function start() {
      space = (await api("/api/me")).space;
      const sdk = {...controls, api, space, username: session.username, viewHost, startSession: async () => active()};
      if (mode === "family") {
        for (const feature of ordered) feature.family?.(sdk);
      } else {
        const navigation = createNativeNavigation(sdk);
        Object.assign(sdk, navigation);
        for (const feature of ordered) feature.workbench?.(sdk);
        await navigation.startWorkbench();
      }
    }
    start().catch(announce);
  }

  mountView("workbench");
  return () => {
    stopView();
    shadow.replaceChildren();
    shadow.adoptedStyleSheets = [];
    for (const name of ["ciosSurface", "user", "domain", "view", "route"]) delete host.dataset[name];
  };
}
