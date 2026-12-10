"use strict";

async function contribute(report, path, key, revision) {
  const {runs} = await api(own("evidence"));
  const status = select("选择状态", [{id: "ready", name: "已完成"}, {id: "blocked", name: "有阻碍"}]);
  const summary = Object.assign(element("textarea"), {required: true, maxLength: 320});
  const mine = report.participants.find(p => p.mine);
  if (mine.summary) { status.value = mine.state; summary.value = mine.summary; }
  const evidence = select("选择证据", [{id: "none", name: "仅提交本人陈述"},
    ...runs.map(r => ({id: r.id, name: proofText(r.proof)}))]);
  evidence.value = "none";
  const preview = element("p", "仅分享填写的状态和结论。", "hint");
  evidence.onchange = () => {
    const selected = runs.find(r => r.id === evidence.value);
    preview.textContent = selected ? "将分享：" + proofText(selected.proof) + " · 组件摘要 " + selected.proof.sha256 :
      "仅分享填写的状态和结论。";
  };
  modal("提交我的进展", form("确认分享给参与者", async () => {
    try {
      await api(path + "/contribute", {state: status.value, summary: summary.value.trim(),
        evidence: evidence.value, revision});
    } catch (err) {
      if (err.status !== 409 && err.status !== 404) throw err;
      await finish(key, "贡献或授权已变化，请核对当前报告。");
      return;
    }
    await finish(key, "已按所示范围分享。");
  }, element("p", "可见成员：" + report.participants.map(p => p.username).join("、")),
  field("我的状态", status), field("给参与者的结论", summary), field("附上本人的运行证据", evidence), preview));
}
async function authorizeStep(report, path, key, mine) {
  const {ids} = await api(resources());
  const notes = await Promise.all(ids.map(id => api(resources() + "/" + id)));
  const source = select("选择本人的资料", notes.map(n => ({id: n.id, name: noteTitle(n.text)})));
  const review = Object.assign(element("input"), {type: "checkbox", checked: true});
  const reviewLabel = element("label", undefined, "member-check");
  reviewLabel.append(review, document.createTextNode("允许本次任务的模型再次读取这份输入，对照标准复核并引用原文"));
  const consent = Object.assign(element("input"), {type: "checkbox", required: true});
  const providerLabel = element("label", undefined, "member-check");
  providerLabel.append(consent, document.createTextNode("同意将这份私人输入、我的分工和验收标准发送给 " +
    report.model + "。提供方可能位于网络上；如勾选复核，模型还会收到草稿和原文片段。"));
  source.addEventListener("change", () => { consent.checked = false; });
  modal("授权我的 Agent", form("确认授权本次任务", async () => {
    const grant = await api(path + "/agent/authorize", {source: source.value, revision: mine.revision,
      schedule: "background", ...(report.providerConsent && consent.checked ? {providerConsent: report.providerConsent} : {}),
      ...(review.checked ? {review: "yes"} : {})});
    await finish(key, grant.startVersion ? "已进入本机队列，可关闭页面，稍后回来复核。" : "已授权，等待其他成员。");
  }, element("p", mine.task), element("p", "验收标准 · " + mine.criterion),
  privateInputField("只读这份私人输入", source, notes), ...(report.providerConsent ? [providerLabel] : []), reviewLabel, element("p", report.model + (report.providerConsent ? " 在全员授权后由桌面工作台执行，请保持桌面应用运行。" : " 在全员授权后由本机服务执行，关闭网页后继续。") + "每轮最多尝试 3 次。结果先由你复核，有效至 " +
    localDate(report.expiresAt) + "。你可以随时撤回。")));
}

const phaseNames = {pending: "待授权", approved: "已授权", running: "执行中", paused: "已暂停，等待本人重试",
  done: "待本人复核", shared: "已分享", changes: "待本人补正"};

function reviewResult(report, path, key, mine) {
  const correcting = mine.phase === "changes";
  const state = select("请选择", [{id: "ready", name: "符合验收标准"}, {id: "blocked", name: "存在阻碍"}]);
  const prior = mine.previousSummary || mine.preview;
  const summary = Object.assign(element("textarea"), {required: true, maxLength: 320, value: prior});
  const source = element("pre");
  const original = element("details");
  original.append(element("summary", "查看模型原稿与复核依据"), element("p", mine.preview));
  if (mine.assessment) {
    original.append(element("strong", mine.assessment.verdict === "supported" ? "Agent 复核 · 有原文支持" : "Agent 复核 · 需要人工核对"),
      element("p", mine.assessment.reason));
    if (mine.assessment.quote) original.append(element("p", "已匹配原文 · " + mine.assessment.quote));
    original.append(element("p", "复核针对模型原稿，仅你可见。", "hint"));
  }
  original.open = true;
  const box = form(correcting ? "确认重新分享" : "确认分享本次结果", async () => {
    const text = summary.value.trim();
    if (!text || (correcting && text === prior)) {
      announce(correcting ? "请按补正要求更新要分享的结论。" : "请填写要分享的结论。");
      return;
    }
    await api(path + "/agent/share", {revision: mine.revision, state: state.value, summary: text});
    await finish(key, "结果已分享给本目标的参与者。");
  }, element("p", "验收标准 · " + mine.criterion), original,
  button("查看我的授权原文", async () => {
    source.textContent = (await api(resources() + "/" + mine.sourceId)).text;
  }), source, field("要分享的结论", summary), field("本人复核", state),
  element("p", "可见成员 · " + report.participants.map(p => p.username).join("、")));
  if (correcting) box.prepend(element("p", "发起人要求 · " + mine.changeRequest));
  modal(correcting ? "补正我的结论" : "复核我的结果", box);
}

function requestChanges(report, participant, path, key) {
  const reason = Object.assign(element("textarea"), {required: true, maxLength: 320});
  modal("退回给 " + participant.username, form("确认退回", async () => {
    await api(path + "/agent/request-changes", {reportVersion: report.reportVersion, member: participant.member,
      reason: reason.value.trim()});
    await finish(key, "已退回，等待该成员补正并重新分享。");
  }, element("p", participant.summary), field("请说明哪里需要补正", reason),
  element("p", "这条说明仅你和该成员可见。退回后，该结论会从共同报告中移除。")));
}

function requestDiagnosticRecheck(report, path, key) {
  const reason = Object.assign(element("textarea"), {required: true, maxLength: 320});
  modal("退回诊断报告", form("确认退回补证", async () => {
    try {
      await api(path + "/diagnosis/request-recheck", {reportVersion: report.reportVersion, reason: reason.value.trim()});
      await finish(key, "已退回，等待分析员补充日志。");
    } catch (err) {
      if (err.status !== 409) throw err;
      await finish(key, "报告已变化，请核对当前版本。");
    }
  }, field("请说明缺少哪段证据", reason), element("p", "退回将撤下当前共享摘要。分析员须重新选择日志并授权本轮诊断。")));
}
function modelControls(report, path, key, mine) {
  const controls = actions();
  if (mine.phase === "pending") controls.append(button("授权我的 Agent", () => authorizeStep(report, path, key, mine), "primary"));
  if (mine.phase === "approved") {
    if (report.participants.some(p => !p.phase || p.phase === "pending")) {
      controls.append(element("p", "等待其他成员授权。"));
    } else if (mine.background) {
      controls.append(element("p", mine.attempts ? "本机服务将重试，可稍后回来查看。" : "本机服务已接收任务。"));
    } else {
      controls.append(button("执行已授权分工", async () => {
        announce("模型正在分别处理各成员授权的资料…");
        await api(path + "/agent/dispatch", {reportVersion: report.reportVersion});
        await finish(key, "执行完成，请核对私人草稿。");
      }, "primary"));
    }
  }
  if (mine.phase === "paused") {
    controls.append(element("p", "本轮尝试已用完，请检查该任务的模型后重试。"),
      button("重试我的分工", async () => {
        await api(path + "/agent/resume", {revision: mine.revision});
        await finish(key, "已重新排队。");
      }));
  }
  if (mine.phase === "done" || mine.phase === "changes")
    controls.append(button(mine.phase === "done" ? "复核我的结果" : "补正我的结论", () => reviewResult(report, path, key, mine), "primary"));
  return controls;
}
function retestPanel(report, g, m) {
  const panel = section("两轮诊断对照");
  const comparison = report.retest;
  if (comparison) {
    if (comparison.state === "compared") {
      const table = element("table", undefined, "diagnostic-comparison");
      const head = table.createTHead().insertRow();
      for (const title of ["核对项", "行动前", "复测"]) {
        const th = element("th", title);
        th.scope = "col";
        head.append(th);
      }
      const body = table.createTBody();
      for (const [label, key] of [["事件数", "eventCount"], ["会话数", "sessionCount"], ["候选规则", "findings"]]) {
        const tr = body.insertRow(), th = element("th", label);
        th.scope = "row";
        tr.append(th);
        for (const side of [comparison.before, comparison.after]) {
          tr.insertCell().textContent = String(side[key]).replace(/^离线诊断候选规则：/, "");
        }
      }
      panel.append(table, element("p", "请结合两份日志的采集范围判断差异。复测未匹配某条规则，仍需证据确认故障是否消除。"));
    } else {
      panel.append(element("p", comparison.state === "unavailable" ? "行动前的验收依据已失效，两轮对照已撤下。" :
        "复测报告签收后，可对照两轮的事件数、会话数和候选规则。"));
    }
    if (comparison.baseline) panel.append(button("查看行动前的报告", () => navigate("mission/" + g + "/" + comparison.baseline)));
  }
  if (report.retestAction) {
    for (const round of report.retestAction.rounds) {
      panel.append(row("复测 · " + localDate(round.created_at), "", button("查看复测", () => navigate("mission/" + g + "/" + round.id))));
    }
    if (report.isOrganizer) panel.append(button("发起行动后复测", () => {
      const requestId = crypto.randomUUID();
      modal("发起行动后复测", form("发送复测给分析员", async () => {
        try {
          const next = await api(goalPath(g, m) + "/diagnosis/retest", {version: report.retestAction.version, requestId});
          await finish("mission/" + g + "/" + next.id, "已发起复测，等待分析员重新选择日志并授权。");
        } catch (error) {
          if (error.status !== 409) throw error;
          await finish("mission/" + g + "/" + m, "验收依据已变化，请核对当前报告。");
        }
      }, row("分析员", report.participants.find(p => !p.mine).username),
      element("p", "沿用本轮 Digital Key 组件。分析员为复测单独授权，复核人签收后双方可查看对照。")));
    }, "primary"));
    else if (!report.retestAction.rounds.length) panel.append(element("p", "复核人可发起复测，由你重新选择日志并授权。"));
  }
  return panel;
}

const releaseLabels = {changes: "发布变更清单", tests: "测试结果清单"};
async function grantRelease(kind, report, path, key, mine) {
  const supplement = report.releaseCheck.stage === "gaps" && kind === "tests";
  const sample = "sample:" + (supplement ? "supplement" : kind);
  const options = [{id: sample, name: supplement ? "合成补证 · 两项测试均通过" :
    kind === "changes" ? "合成变更 · CHG-101、CHG-102" : "合成测试 · 只有 CHG-101 通过"}];
  const notes = await savedInputs();
  const source = select("请选择清单", [...options, ...notes]);
  source.value = sample;
  const format = kind === "changes" ? "每行填写变更编号，可附说明，如 CHG-102 收件箱筛选。" :
    "每行填写编号和测试状态，如 CHG-102 PASS。状态支持 PASS、FAIL、SKIP。";
  modal("授权" + releaseLabels[kind], form("授权并核对", async () => {
    await api(path + "/release/authorize", {kind, source: source.value, revision: mine.revision,
      consent: "share-release-ids-status-lines-v1"});
    await finish(key, "已授权本次清单，核对结果随双方有效输入更新。");
  }, privateInputField("本次使用的清单", source, notes), element("p", format),
  element("p", "本机核对工具将编号、测试状态和行号提供给本目标参与者。私人原文保留在你的空间。")));
}

function releasePanel(report, path, key, mine) {
  const check = report.releaseCheck, panel = section(check.tool);
  panel.append(element("p", check.stage === "awaiting" ? "等待资料持有人授权本次清单。" :
    "共核对 " + check.total + " 项变更，待补证 " + check.gaps + " 项。"));
  if (check.examples?.length) panel.append(element("p", "本次使用合成样例 · " + check.examples.join("、")));
  for (const r of check.rows || []) {
    const status = {PASS: "通过", FAIL: "失败", SKIP: "跳过", MISSING: "缺少测试记录"}[r.status];
    panel.append(row(r.change + " · " + status, "变更清单第 " + r.changeLine + " 行" +
      (r.testLine ? " · 测试清单第 " + r.testLine + " 行" : " · 测试结果中没有对应编号")));
  }
  for (const input of check.mine) {
    const label = !input.authorized ? "授权" + releaseLabels[input.kind] :
      input.kind === "tests" && check.stage === "gaps" ? "补充测试结果" : "更换" + releaseLabels[input.kind];
    panel.append(button(label, () => grantRelease(input.kind, report, path, key, mine)));
  }
  return panel;
}

async function reportView(g, m, ticket) {
  const path = goalPath(g, m), key = "mission/" + g + "/" + m;
  const report = await api(path);
  const block = section(report.title);
  if (report.schedulerParent) block.append(button("返回跨 Agent 总报告", () => navigate("mission/" + g + "/" + report.schedulerParent)));
  if (report.agentPlugin) block.append(row(report.agentPlugin.name, report.agentPlugin.id + " · " + report.agentPlugin.version));
  if (viewHost.data.nativeChat) {
    block.append(button("在对话中查看进度", () => openNativeChat(g, {mission: m})),
      element("p", "可问“进展如何”或“签收了吗”。进度和签收版本会保存在本机对话历史中。", "hint"));
  }
  if (report.state !== "open") {
    block.append(empty(report.state === "closed" ? "目标已关闭。" : "授权已到期。"));
    return block;
  }
  block.append(element("p", "发起人 " + report.organizer + " · 有效至 " + localDate(report.expiresAt)),
    element("h3", report.diagnosis && report.outcome === "blocked" ? "等待补充日志" : outcomeLabels[report.outcome]),
    element("p", "已完成 " + report.counts.ready + (report.diagnosis ? " · 待补证 " : " · 有阻碍 ") +
      report.counts.blocked + " · 待提交 " + report.counts.pending + " · 已失效 " + report.counts.unavailable));
  if (report.branches) {
    const panel = section("跨 Agent 分工与证据");
    for (const branch of report.branches) {
      const item = row(branch.name + " · " + branch.version, branch.goal || "分工已失效");
      item.append(element("p", [...(branch.members || []), outcomeLabels[branch.state] || "已失效"].join(" · ")));
      if (branch.evidence) item.append(element("p", branch.evidence));
      if (branch.id) item.append(button("查看分工与证据", () => navigate("mission/" + g + "/" + branch.id)));
      panel.append(item);
    }
    block.append(panel);
  }
  const mine = report.participants.find(p => p.mine);
  const canReturn = report.model && report.isOrganizer && !report.receipt &&
    report.participants.every(p => p.phase && p.phase !== "pending");
  if (report.diagnosis) block.append(row("Digital Key BLE Reliability Agent · " + report.diagnosis.version,
    (report.retest ? "沿用原诊断组件" : report.diagnosis.model + " 选型") + " · 复核人 " + report.organizer));
  if (report.diagnosis?.agents) {
    const {analyst, status} = report.diagnosis.agents;
    const verified = status === "verified";
    const panel = section("三个 Agent 的处理记录");
    panel.append(row("分发 Agent", (report.retest ? "沿用已签收行动的分工" : "已按组内成员的有效调用许可选人") +
      " · " + analyst + " · Digital Key " + report.diagnosis.version),
      row("分析 Agent", verified ? "已执行 Digital Key 并交付诊断摘要" : status === "mismatch" ? "已执行，等待补证" :
        status === "unavailable" ? "证据已失效" : "等待 " + analyst + " 授权本次日志"),
      row("验证 Agent", verified ? "已独立核对日志摘要、事件数、引用行，并复算会话和候选规则" :
        status === "mismatch" ? "证据不一致，已阻止签收" : status === "unavailable" ? "当前验证失效" : "等待可验证的分析结果"),
      row("复核人 · " + report.organizer, report.receipt ? "已签收" : verified ? "等待签收" : "等待验证通过"));
    block.append(panel);
  }
  if (mine?.background && ["approved", "running"].includes(mine.phase)) {
    const delay = report.participants.some(p => p.phase === "pending") ? 15000 : 2500;
    const refresh = () => {
      if (ticket !== revision() || viewHost.hidden || route() !== key) return;
      if (dialog.open) viewHost.later(refresh, delay);
      else draw();
    };
    viewHost.later(refresh, delay);
  }
  for (const p of report.participants) {
    const item = row(p.username, p.recheckRequest ? "待补证" : seatLabels[p.state]);
    if (p.recheckRequest) item.append(row(report.diagnosis?.agents?.status === "mismatch" ? "验证 Agent 要求补证" : "复核人要求补充", p.recheckRequest));
    if (p.task) {
      const detail = element("div", undefined, "mission-statement");
      detail.append(element("strong", p.task), element("p", "验收标准 · " + p.criterion),
        element("p", report.model + " · " + phaseNames[p.phase]));
      if (p.changeRequest) detail.append(element("p", "补正要求 · " + p.changeRequest));
      item.append(detail);
    }
    if (p.summary) {
      const detail = element("div", undefined, "mission-statement");
      const label = report.diagnosis && p.evidence ? "组件结果" : !report.model ? "本人陈述" : p.editedByMember ? "本人修订的结论" : "经本人复核的模型结果";
      detail.append(element("p", label + " · " + p.summary));
      if (canReturn && p.member)
        detail.append(button("退回给 " + p.username + " 补正", () => requestChanges(report, p, path, key)));
      if (p.evidence) {
        const source = element("details");
        source.append(element("summary", "CIOS 运行证据 · " + proofText(p.evidence)),
          element("p", "组件 SHA-256 · " + p.evidence.sha256));
        detail.append(source);
      }
      item.append(detail);
    }
    block.append(item);
  }
  if (report.releaseCheck) block.append(releasePanel(report, path, key, mine));
  const controls = report.branches || report.diagnosis || report.releaseCheck ? actions() : report.model ? modelControls(report, path, key, mine) : actions(button("提交我的进展", () => contribute(report, path, key, mine.revision), "primary"));
  if (report.diagnosis && !report.isOrganizer) {
    if (mine.state === "pending" || mine.recheckRequest) {
      const {components} = await api("/api/components");
      const allowed = components.some(component => component.manifest.metadata.id === "digital-key-reliability" &&
        component.manifest.metadata.version === report.diagnosis.version);
      if (allowed) controls.append(button(mine.recheckRequest ? "补充日志并重新授权" : "选择日志并授权",
        () => authorizeDiagnosis(report, path, key, mine), "primary"));
      else controls.append(empty("你的企业账号需要 Digital Key 0.5.0 调用许可才能执行。"));
    }
    if (mine.privateRun && viewActions.has("diagnosticReport")) controls.append(button("查看我的私人诊断", () => viewActions.get("diagnosticReport")(mine.privateRun)));
  }
  if (report.receipt && (report.diagnosis || !report.decision)) {
    const receipt = element("details", undefined, "report-receipt");
    receipt.append(element("summary", "已验收 · " + report.receipt.reviewer),
      element("p", localDate(report.receipt.acceptedAt) + " · 报告版本 " + report.receipt.version));
    block.append(receipt);
  } else if (!report.decision && report.outcome === "complete" && report.isOrganizer) {
    if (report.scheduled) controls.append(element("p", "本项已完成，由发起人在跨 Agent 总报告统一签收。"));
    else controls.append(button("验收这份报告", () => modal("验收当前版本", form("确认验收", async () => {
      try {
        await api(path + "/accept-report", {reportVersion: report.reportVersion});
        await finish(key, "已生成本版验收回执。");
      } catch (err) {
        if (err.status !== 409) throw err;
        await finish(key, "报告已变化，请重新阅读后验收。");
      }
    }, element("p", report.branches ? "请核对每项分工的证据。任一分工撤回授权或更新结果，都需要重新签收。" : "你已核对参与者的陈述和附带的运行证据。此后贡献或授权变化时，回执会失效。")))));
    if (report.diagnosis) controls.append(button("退回补充日志", () => requestDiagnosticRecheck(report, path, key)));
  }
  if (report.decision || (report.diagnosis && report.isOrganizer && report.receipt)) {
    const showDecision = viewActions.get("decision");
    if (showDecision) block.append(showDecision(report, path, key));
    else if (report.decision) block.append(empty("查看议案和执行任务，请在桌面插件中启用多人会签。"));
  }
  if (report.retest || report.retestAction) block.append(retestPanel(report, g, m));
  const mayWithdraw = report.branches ? false : report.releaseCheck ? report.releaseCheck.mine.some(sheet => sheet.authorized) : report.diagnosis ? !report.isOrganizer : mine.state !== "pending" || (mine.phase && mine.phase !== "pending");
  if (mayWithdraw) controls.append(button(report.model || report.diagnosis || report.releaseCheck ? "撤回我的授权" : "撤回我的贡献", () => modal("撤回我的贡献",
    form("确认撤回", async () => {
      await api(path + "/withdraw", {revision: mine.revision});
      await finish(key, "你的贡献已从报告移除。");
    }, element("p", "再次读取报告时，其他参与者将无法查看这份结论和证据。")))));
  if (report.isOrganizer) controls.append(button("关闭目标", () => modal("关闭协作目标", form("确认关闭目标", async () => {
    await api(path + "/close", {});
    await finish(key, "目标已关闭。");
  }, element("p", report.branches ? "关闭总目标会同时关闭所有分工并撤回其贡献。" : "关闭后，所有参与者的贡献将被清除。")))));
  block.append(controls);
  return block;
}
function privateInputField(label, source, notes) {
  const group = element("div", undefined, "private-input-field");
  const preview = element("pre", "", "read");
  source.addEventListener("change", () => {
    preview.textContent = notes.find(note => note.id === source.value)?.text || "";
    preview.hidden = !preview.textContent;
  });
  preview.hidden = true;
  const add = button("新增本次资料", () => {
    const authorization = source.form, title = $("#dialog-title").textContent;
    const restore = () => { modal(title, authorization); source.focus(); };
    const editor = privateInputForm(note => {
      notes.push(note);
      source.add(new Option(note.name, note.id));
      source.value = note.id;
      source.dispatchEvent(new Event("change"));
      restore();
      announce("资料已保存到你的私人空间。请核对原文，再确认本次授权。");
    }, element("p", "保存后返回当前授权窗口。只有确认授权后，Agent 才能使用这份资料。"));
    editor.append(button("返回授权窗口", restore));
    modal("新增本次资料", editor);
    editor.querySelector("textarea").focus();
  });
  group.append(field(label, source), preview, add);
  return group;
}

details.set("mission", {
  tab: "goals", title: "协作报告", description: "团队 Agent 按成员当前授权汇总进展。",
  refresh: "刷新报告", validate: parts => parts.length === 3 && parts.slice(1).every(isId),
  render: (parts, ticket) => reportView(parts[1], parts[2], ticket)
});
