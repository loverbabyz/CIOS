"use strict";

function isBleDiagnostic(component) {
  return component.manifest.spec.adapter === "dkra-events-macos/v1" && component.manifest.metadata.version === "0.5.0";
}

function createInput() {
  modal("保存私人输入", privateInputForm(() => finish("tools", "已保存，可以选择组件运行。")));
}
async function diagnosticReport(runId, submitResult) {
  const view = revision();
  const run = await api(own("runs/" + runId));
  if (run.status !== "succeeded" || !run.artifact) throw Error("此运行没有可读取的诊断产物。");
  const [input, artifact] = await Promise.all([run.input, run.artifact].map(id => api(resources() + "/" + id)));
  const output = JSON.parse(artifact.text);
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(input.text));
  const hex = Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, "0")).join("");
  if (output.schema !== "cios.dkra-summary/v1" || output.logSha256 !== hex) throw Error("诊断产物与输入无法对应。");
  const body = element("div");
  body.append(row("Digital Key BLE Reliability Agent · " + run.version,
    "日志行数 " + output.lineCount + " · 事件数 " + output.eventCount + " · 会话数 " + output.sessionCount));
  const rules = section("候选规则");
  for (const rule of output.candidateRules) rules.append(row(rule.id, "证据等级 · " + rule.level));
  if (!output.candidateRules.length) rules.append(empty("本次分析未返回候选规则。"));
  const refs = section("日志证据行");
  const lines = input.text.split(/\r\n|\n|\r/);
  for (const ref of output.evidenceLines) {
    const match = /^L([1-9]\d*)$/.exec(ref);
    if (match && Number(match[1]) <= lines.length) refs.append(row(ref, lines[Number(match[1]) - 1]));
  }
  const hashes = element("details");
  hashes.append(element("summary", "查看校验摘要"), row("输入日志 SHA-256", hex),
    row("规则 SHA-256", output.rulesSha256), row("组件 SHA-256", run.sha256));
  body.append(rules, refs, hashes);
  if (submitResult) body.append(button("用这份证据提交任务", () => submitResult(run.id,
    "已复核 BLE 诊断，共 " + output.eventCount + " 个事件、" + output.sessionCount + " 个会话。"), "primary"));
  if (view === revision()) modal("我的 BLE 诊断报告", body);
}
async function invokeComponent(component, returnTo = "tools", submitResult = null) {
  const diagnostic = isBleDiagnostic(component);
  const options = diagnostic ? [{id: "example", name: "随包合成样例 · 连接开始与超时"}] : [];
  if (!diagnostic) options.push(...await savedInputs());
  if (!options.length) {
    const block = element("div");
    block.append(empty("先保存一份属于自己的输入。"), button("保存私人输入", createInput));
    modal("运行组件", block);
    return;
  }
  const source = select("选择一条私人资料", options);
  let key = crypto.randomUUID();
  source.onchange = () => { key = crypto.randomUUID(); };
  const extra = [];
  if (diagnostic) {
    const load = button("选择已保存的私人输入", async () => {
      const entries = await savedInputs();
      if (!entries.length) return announce("当前空间没有已保存的输入，可使用随包样例。");
      for (const entry of entries) source.add(new Option(entry.name, entry.id));
      source.value = "";
      source.onchange();
      load.hidden = true;
      source.focus();
    });
    extra.push(load, element("p", "使用随包样例时，CIOS 会在你的空间保存这份合成日志。"));
  }
  if (diagnostic) source.value = "example";
  modal(diagnostic ? "运行 Digital Key BLE 诊断" : component.manifest.metadata.id, form("确认运行", async event => {
    const submittedForm = event.currentTarget, view = revision();
    const selected = source.value === "example" ? {example: "synthetic-ble"} : {resource: source.value};
    const result = await api(own("components/" + component.id + "/runs"), {requestId: key, ...selected});
    if (diagnostic && (view !== revision() || !dialog.open || !dialog.contains(submittedForm))) return;
    if (result.status !== "succeeded") {
      if (result.status !== "running") key = crypto.randomUUID();
      throw Error(diagnostic && result.error === "INVALID_INPUT" ? "输入须为 dkra-event/1 格式的合成 JSONL 日志。" :
        (result.error || "运行尚未完成，请稍后重试。"));
    }
    await finish(returnTo, "组件已完成，证据只保存在你的空间。");
    if (diagnostic) await diagnosticReport(result.id, submitResult);
  }, field("私人输入", source), ...extra, element("p", "使用版本 " + component.manifest.metadata.version + "，结果先存入个人空间。")));
}
async function chooseComponent(returnTo, submitResult) {
  const {components} = await api("/api/components");
  const list = actions(...components.map(c => button(isBleDiagnostic(c) ? "Digital Key BLE 诊断 · 0.5.0" :
    c.manifest.metadata.id, () => invokeComponent(c, returnTo, submitResult))));
  if (!components.length) list.append(empty("你还没有获准使用的组件，可以直接填写执行结果。"));
  modal("选择已授权组件", list);
}

async function releaseRolePanel() {
  const panel = section("我在发布核对中的职责");
  panel.append(element("p", "登记后，分发 Agent 可在该空间把相应的清单交给你核对。每次使用资料都需另行授权。"));
  for (const group of await groups()) {
    const path = groupPath(group) + "/release-role";
    const current = await api(path);
    const choice = select("选择职责", [{id: "none", name: "未登记"}, {id: "changes", name: "提供发布变更清单"},
      {id: "tests", name: "提供测试结果清单"}, {id: "both", name: "提供两份清单"}]);
    choice.value = current.role;
    panel.append(form("保存发布职责", async () => {
      await api(path, {role: choice.value});
      await finish("tools", "已保存本空间的发布职责。");
    }, field(group.name + " · 发布职责", choice)));
  }
  return panel;
}
async function toolsView() {
  const part = document.createDocumentFragment();
  const [{components}, {runs}] = await Promise.all([api("/api/components"), api(own("evidence"))]);
  const available = section("获准使用的组件");
  for (const c of components) available.append(row(c.manifest.metadata.id, c.manifest.metadata.version,
    button(isBleDiagnostic(c) ? "运行 BLE 诊断" : "运行组件", () => invokeComponent(c))));
  if (!components.length) available.append(empty("此账号尚无组件调用许可。仍可在目标中提交自己的进展。"));
  const receipts = section("我的运行证据");
  for (const r of runs) {
    const controls = r.proof.component === "digital-key-reliability" && r.proof.version === "0.5.0" && Object.hasOwn(r.proof.metrics, "eventCount") ?
      [button("查看私人诊断", () => diagnosticReport(r.id))] : [];
    receipts.append(row(proofText(r.proof), "组件 SHA-256 · " + r.proof.sha256, ...controls));
  }
  if (!runs.length) receipts.append(empty("尚无可引用的成功运行。"));
  part.append(available, receipts);
  if (viewHost.data.domain === "enterprise") part.append(await releaseRolePanel());
  return part;
}

pages.set("tools", {label: "我的能力", render: toolsView, action: () => button("保存私人输入", createInput)});
viewActions.set("diagnosticReport", diagnosticReport);
viewActions.set("chooseComponent", chooseComponent);
