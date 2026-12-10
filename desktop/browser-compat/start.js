"use strict";
(async () => {
  const response = await fetch("/api/session", {credentials:"same-origin", cache:"no-store"});
  if (!response.ok) throw Error("无法连接 CIOS 域服务。");
  const session = await response.json();
  const enterprise = session.trustDomain === "enterprise";
  const workbench = enterprise || location.pathname === "/workbench/";
  const style = document.createElement("link");
  style.rel = "stylesheet";
  style.href = workbench ? "/workbench/style.css" : "/web/style.css";
  document.head.append(style);
  async function load(path) {
    const script = document.createElement("script");
    await new Promise((resolve,reject) => {
      script.onload = resolve;
      script.onerror = () => reject(Error("无法加载 CIOS 客户端。"));
      script.src = path;
      document.head.append(script);
    });
  }
  await load("/client/account.js");
  await window.ciosMountAccount({domain:enterprise ? "enterprise" : "family",
    view:workbench ? "workbench" : "family", features:["cios-family-notebook"], session});
  await load("/workbench/session.js");
  if (workbench) await load("/workbench/app.js");
  else for (const name of ["availability", "personal", "app"]) await load("/web/" + name + ".js");
})().catch(error => {
  const notice = document.querySelector("#notice, [role=status]");
  if (notice) notice.textContent = error.message;
});
