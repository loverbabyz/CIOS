"use strict";

function pluginInstall(group, manifest) {
  if (!manifest || typeof manifest !== "object" || !Array.isArray(manifest.steps) || !Array.isArray(manifest.triggers))
    throw Error("请选择包含触发词和成员分工的 CIOS Agent 清单。");
  const steps = element("ol");
  for (const s of manifest.steps) steps.append(element("li", s.task + " · " + s.criterion));
  modal("安装 Agent 插件", form("确认安装", async () => {
    await api(groupPath(group) + "/agent-plugins", {manifest: JSON.stringify(manifest)});
    await finish("agents", "已安装。启用后调度器可向这个 Agent 派发新目标。");
  }, row(manifest.name, manifest.id + " · " + manifest.version), element("p", manifest.description),
  row("触发词", manifest.triggers.join("、")), steps, element("p", "每位成员需授权自己的输入。空间创建者和 Agent 管理员可以启用已安装的插件。")));
}

async function pluginsView() {
  const content = document.createDocumentFragment();
  const teams = await groups();
  if (!teams.length) content.append(empty("加入或创建协作空间后，可在这里查看该空间的 Agent。"));
  for (const group of teams) {
    const path = groupPath(group) + "/agent-plugins";
    const catalog = await api(path), block = section(group.name);
    for (const p of catalog.plugins) {
      const controls = [];
      if (p.enabled && p.canDispatch !== false && details.has("mission")) controls.push(button("发起目标", () => {
        const goal = input(160);
        if (p.id === "scenario-scheduler") goal.placeholder = "请描述要协作完成的目标";
        else goal.value = p.triggers?.[0] || (p.id === "release-check" ? "核对发布变更和测试结果" : "从数字钥匙连接日志找出超时线索");
        const requestId = crypto.randomUUID();
        modal(p.name, form("分发协作目标", async () => {
          const reply = await api(groupPath(group) + "/capabilities/dispatch", {goal: goal.value.trim(), requestId,
            agentId: p.id, agentVersion: p.version});
          if (!reply.id) return announce(reply.message || "未能派发目标。");
          await finish("mission/" + group.id + "/" + reply.id, "目标已分发。");
        }, field("协作目标", goal)));
      }));
      if (catalog.canManage) controls.push(button(p.enabled ? "停用" : "启用", async () => {
        await api(path, {id: p.id, version: p.version, enabled: p.enabled ? "no" : "yes"});
        await draw(p.enabled ? "已停止接收新目标，已有任务仍可按原授权处理。" : "已启用，可从工作台或原生对话派发目标。");
      }));
      block.append(row(p.name, [p.id + " · " + p.version, p.enabled ? "已启用" : "已停用", p.description,
        p.triggers?.length ? "触发词：" + p.triggers.join("、") : ""].filter(Boolean).join(" ｜ "), ...controls));
    }
    if (!catalog.plugins.length) block.append(empty("本空间尚未安装 Agent 插件。"));
    if (catalog.canManage) {
      const file = Object.assign(element("input"), {type: "file", accept: ".json,application/json", required: true});
      block.append(button("从文件安装", () => modal("选择 Agent 清单", form("查看清单", async () => {
        if (file.files[0].size > 8192) throw Error("清单最大为 8 KB。");
        let manifest;
        try { manifest = JSON.parse(await file.files[0].text()); } catch { throw Error("无法读取 JSON 清单。"); }
        pluginInstall(group, manifest);
      }, field("Agent 插件清单（JSON）", file)))));
      if (!catalog.plugins.some(p => p.id === catalog.example.id && p.version === catalog.example.version))
        block.append(button("安装交接核验示例", () => pluginInstall(group, catalog.example)));
      const project = catalog.projectExample;
      if (project && !catalog.plugins.some(p => p.id === project.id && p.version === project.version))
        block.append(button("安装双项目进展核对", () => pluginInstall(group, project)));
    }
    content.append(block);
  }
  return content;
}

pages.set("agents", {label: "Agent 插件", render: pluginsView});
