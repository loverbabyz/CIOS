"use strict";
(async () => {
  const state = document.querySelector("[role=status]");
  const response = await fetch(location.pathname + "config", {cache:"no-store"});
  if (!response.ok) throw Error("无法读取已启用的界面插件。");
  const config = await response.json();
  const events = new EventSource("/app/events");
  events.onmessage = event => { if (Number(event.data) !== config.revision) location.reload(); };
  window.addEventListener("pagehide", () => events.close(), {once:true});

  if (!config.features.includes("cios-accounts")) {
    state.textContent = "请在桌面插件管理中启用 CIOS 多用户账户。";
    return;
  }
  if (config.view === "family" && !config.features.includes("cios-family-notebook")) {
    location.replace("/app/#desk");
    return;
  }
  async function load(src) {
    const script = document.createElement("script");
    await new Promise((resolve, reject) => {
      script.onload = resolve;
      script.onerror = () => reject(Error("界面插件加载失败，请刷新重试。"));
      script.src = src;
      document.head.append(script);
    });
  }
  const bootstrap = "/plugins/cios-accounts/assets/bootstrap.js";
  await load(bootstrap);
  await window.ciosMountAccount(config);
  window.ciosFeatures = config.features;
  if (config.view === "workbench") {
    await load("/plugins/cios-accounts/assets/session.js");
    await load("/shell/navigation.js");
  }
  for (const src of config.scripts) {
    if (src !== bootstrap && !(config.view === "workbench" && src === "/plugins/cios-accounts/assets/session.js")) await load(src);
  }
  if (config.view === "workbench") await startWorkbench();
})().catch(error => {
  const notice = document.getElementById("notice") || document.querySelector("[role=status]");
  if (notice) notice.textContent = error.message;
});
