"use strict";

function decisionTaskPanel(report, path, key, send) {
  const d = report.decision, task = d.task;
  if (d.parallel) return parallelPanel(report, path, key, send);
  const panel = section("议案执行任务");
  const version = report.decision.receipt.version;
  if (!task) {
    if (report.isOrganizer) panel.append(button("转为执行任务", () => {
      const candidate = select("选择认领范围", [{id: "any", name: "任一会签人均可认领"},
        ...report.participants.map(p => ({id: p.member, name: p.username}))]);
      candidate.value = "any";
      modal("将已通过的议案转为任务", form("创建任务", () => send("task/convert", {version, candidate: candidate.value}),
        element("p", d.proposal), field("谁可以认领", candidate)));
    }, "primary"));
    if (report.isOrganizer) panel.append(button("让 Agent 拆分", () => splitPreview(report, path, send)));
    else panel.append(element("p", "等待发起人将本议案转为任务。"));
    return panel;
  }
  taskControls(panel, task, report, path, key, send, "task");
  return panel;
}

function splitPreview(report, path, send, selected = 2, previous = null) {
  const choices = report.participants.slice(1).map((_, i) => ({id: String(i + 2), name: (i + 2) + " 项"}));
  const count = select("选择项数", choices);
  count.value = String(selected);
  const version = report.decision.receipt.version;
  modal("拆分已通过的议案", form("生成子任务草案", async () => {
    announce("模型正在根据已会签议案生成分工…");
    const request = {version, count: count.value, ...(report.providerConsent ? {providerConsent: report.providerConsent} : {})};
    if (previous) request.ticket = previous.ticket;
    const draft = await api(path + "/decision/parallel/preview", request);
    splitReview(report, path, send, draft);
  }, element("p", report.decision.proposal), ...(report.providerConsent ? [
    element("p", "提交后，会签议案、分工及核对要求将交给 " + (report.model || report.diagnosis.model) + " 处理。该提供方可能联网。")
  ] : []), field("拆成几项", count)));
}

function splitReview(report, path, send, draft) {
  const panel = element("div");
  panel.append(row("已通过的议案", report.decision.proposal), element("p", draft.model),
    ...draft.steps.map((s, i) => row("子任务 " + (i + 1) + " · " + s.task, "验收标准 · " + s.criterion)));
  if (!draft.checks) {
    panel.append(element("p", "此服务需要重启到新版后才能核对草案。"));
    return modal("核对并行分工", panel);
  }
  const missing = draft.checks.filter(c => !c.target);
  panel.append(element("h3", "原议案逐项核对 · " + (draft.checks.length - missing.length) + " / " + draft.checks.length));
  for (const c of draft.checks) {
    const match = c.target === "flow" ? "协作流程" : "子任务 " + c.target;
    panel.append(row(c.target ? c.source : "缺项 · " + c.source, c.target ? match + " · " + c.evidence : c.reason));
  }
  if (missing.length) panel.append(element("p", "请补齐缺项或重新拆分，再发布子任务。"));
  const controls = actions();
  controls.append(button("补正分工草案", () => editSplit(report, path, send, draft)),
    button("重新拆分", () => splitPreview(report, path, send,
      Math.min(report.participants.length, 4, draft.steps.length + missing.length), draft)));
  if (draft.complete) controls.append(button("确认发布子任务", () => send("parallel/publish",
    {version: report.decision.receipt.version, ticket: draft.ticket}), "primary"));
  panel.append(controls);
  modal("核对并行分工", panel);
}

function editSplit(report, path, send, draft) {
  const rows = element("div");
  const errors = draft.checks.filter(c => !c.target).map(c => row("缺项 · " + c.source, c.reason));
  const max = Math.min(4, report.participants.length);
  function appendStep(step) {
    const i = rows.children.length + 1;
    const group = element("div");
    for (const [label, value] of [["执行内容", step.task], ["验收标准", step.criterion]]) {
      group.append(field("子任务 " + i + " " + label, Object.assign(element("textarea"),
        {required: true, maxLength: 240, value})));
    }
    rows.append(group);
  }
  draft.steps.forEach(appendStep);
  const add = button("添加子任务", () => { appendStep({task: "", criterion: ""}); sync(); });
  const remove = button("移除最后一项", () => { rows.lastElementChild.remove(); sync(); });
  function sync() {
    add.hidden = rows.children.length >= max;
    remove.hidden = rows.children.length <= 2;
  }
  sync();
  modal("补正分工草案", form("重新核对草案", async () => {
    const pairs = Array.from(rows.children, group => Array.from(group.querySelectorAll("textarea"), f => f.value.trim()));
    announce("正在逐项核对补正后的草案…");
    const checked = await api(path + "/decision/parallel/recheck", {version: report.decision.receipt.version,
      ticket: draft.ticket, tasks: pairs.map(p => p[0]), criteria: pairs.map(p => p[1]),
      ...(report.providerConsent ? {providerConsent: report.providerConsent} : {})});
    splitReview(report, path, send, checked);
  }, row("已通过的议案", report.decision.proposal), ...(report.providerConsent ? [element("p", "补正内容与原议案将发送给 " + draft.model + " 重新核对。")] : []), ...errors, rows, add, remove));
}

function parallelPanel(report, path, key, send) {
  const batch = report.decision.parallel, panel = section("并行子任务");
  panel.append(element("p", "已提交 " + batch.submitted + " / " + batch.count + " · " + batch.model));
  for (const task of batch.items) {
    const card = element("article", undefined, "section");
    card.append(element("h3", "子任务 " + task.position + " · " + task.title), element("p", "验收标准 · " + task.criterion));
    taskControls(card, task, report, path, key, send, "parallel/" + task.id);
    panel.append(card);
  }
  if (batch.myAction === "review-parallel") panel.append(button("汇总验收子任务", () => {
    const summary = Object.assign(element("textarea"), {required: true, maxLength: 800});
    modal("汇总验收", form("确认汇总验收", () => send("parallel/review", {version: report.decision.receipt.version,
      snapshot: batch.snapshot, summary: summary.value.trim()}), row("已通过的议案", report.decision.proposal),
      ...batch.items.map(t => row(t.title + " · " + t.assignee,
        ["验收标准 · " + t.criterion, t.result, t.evidence && proofText(t.evidence)].filter(Boolean).join(" ｜ "))),
      field("汇总验收结论", summary)));
  }, "primary"));
  if (batch.review) panel.append(row("已汇总验收", batch.review.summary),
    row("验收人 · " + batch.review.reviewer, localDate(batch.review.acceptedAt)), element("p", "结果版本 · " + batch.review.version));
  return panel;
}

function taskControls(panel, task, report, path, key, send, prefix) {
  const d = report.decision, version = report.decision.receipt.version;
  const states = {open: "待认领", claimed: "已认领", running: "执行中", submitted: task.position ? "已提交" : "待验收", done: "已验收"};
  panel.append(row(states[task.state], task.assignee ? "执行人 · " + task.assignee :
    "可认领 · " + (task.candidate || "任一会签人")));
  const change = (op, values = {}) => send(prefix + "/" + op, {version, revision: task.revision, ...values});
  if (task.myAction === "claim-task") panel.append(button("认领任务", () => change("claim"), "primary"));
  if (task.myAction === "start-task") panel.append(button("开始执行", () => change("start"), "primary"));
  if (task.myAction === "submit-task") {
    const submitResult = async (runId = "", summary = "") => {
      const {runs} = await api(path + "/decision/" + prefix + "/evidence");
      if (runId && !runs.some(r => r.id === runId)) throw Error("这份证据已不可用于当前任务，请刷新报告。");
      const result = Object.assign(element("textarea"), {required: true, maxLength: 800, value: summary});
      const evidence = select("选择运行证据", [{id: "none", name: "仅提交执行说明"},
        ...runs.map(r => ({id: r.id, name: proofText(r.proof)}))]);
      evidence.value = runId || "none";
      modal("提交执行结果", form("确认提交结果", () => change("submit", {result: result.value.trim(), evidence: evidence.value}),
        field("完成了什么？", result), field("附上本次执行期间的组件摘要", evidence),
        element("p", "会签人可以看到你的说明和所选摘要。私人输入留在你的空间。")));
    };
    const choose = viewActions.get("chooseComponent");
    if (choose) panel.append(button("运行我的组件", () => choose(key, submitResult)));
    panel.append(button("提交执行结果", () => submitResult(), "primary"));
  }
  if (task.mine && ["claimed", "running"].includes(task.state)) panel.append(button("交回任务", () =>
    modal("交回任务", form("确认交回", () => change("release"), element("p", "任务将回到待认领状态。")))));
  if (task.submittedAt) {
    panel.append(row("执行结果", task.result), element("p", "提交时间 · " + localDate(task.submittedAt)));
    if (task.evidence) panel.append(row("运行证据", proofText(task.evidence)), element("p", "组件 SHA-256 · " + task.evidence.sha256));
    if (task.acceptedAt) panel.append(row("验收人 · " + report.organizer, localDate(task.acceptedAt)));
  }
  if (task.myAction === "accept-task") panel.append(button("验收执行结果", () =>
    modal("核对议案与结果", form("确认验收", () => change("accept"),
      row("已会签议案", d.proposal), row("执行人 · " + task.assignee, task.result),
      element("p", task.evidence ? proofText(task.evidence) : "执行人仅提交了说明。"))), "primary"));
}

function jointPanel(report, path, key) {
  const d = report.decision || {state: "draft", round: "0"};
  const panel = section(report.diagnosis ? "诊断后续行动" : "共同决策");
  panel.classList.add("joint-decision");
  const send = async (operation, data) => {
    try {
      await api(path + "/decision/" + operation, data);
      await finish(key, "已保存。");
    } catch (err) {
      if (err.status !== 409) throw err;
      await finish(key, /^(task|parallel)\//.test(operation) ? "任务状态已变化，请核对当前执行人和进度。" : "报告或议案已变化，请核对最新版本。");
    }
  };
  if (d.state === "collecting" || d.state === "draft") {
    panel.append(element("p", report.diagnosis ? "诊断已签收。复核人可拟定行动，由复核人和分析员分别会签。" : d.state === "collecting" ? "全员完成并分享结论后，发起人可提出行动议案。" : "结论已收齐，等待发起人提出行动议案。"));
  } else {
    const agreed = d.votes.filter(v => v.choice === "agree").length;
    panel.append(element("h3", "第 " + d.round + " 轮议案"), element("p", d.proposal),
      element("p", "同意 " + agreed + " / " + d.votes.length));
    for (const v of d.votes) {
      const status = {agree: "已同意", pending: "待表态", revise: "要求修改"}[v.choice];
      panel.append(row(v.username, v.reason ? status + " · " + v.reason : status));
    }
    if (d.state === "changes") panel.append(element("p", "本轮已退回。发起人更新议案后，全员需重新会签。"));
  }
  if (report.isOrganizer && ["draft", "changes"].includes(d.state)) {
    panel.append(button(report.diagnosis ? "拟定诊断后续行动" : "拟定行动议案", () => {
      const evidence = report.diagnosis && report.participants.find(p => p.evidence);
      const metrics = evidence && evidence.evidence.metrics;
      const suggestion = metrics ? `核对本次 ${metrics.sessionCount} 个会话、${metrics.eventCount} 个事件的诊断结果，记录候选规则与证据之间的对应关系，提交复核人验收。` : "";
      const text = Object.assign(element("textarea"), {required: true, maxLength: 320, value: d.proposal || suggestion});
      modal("拟定行动议案", form("提交全员会签", async () => {
        if (d.proposal === text.value.trim()) throw Error("请根据异议修改议案内容。");
        await send("propose", {text: text.value.trim(), reportVersion: report.reportVersion, round: d.round});
      }, field("建议大家共同采取什么行动？", text), element("p", "议案对本目标的全部成员可见。提交后，你也需要单独表态。")));
    }, "primary"));
  }
  if (d.state === "voting") {
    if (!d.myChoice) panel.append(button("同意本轮议案", () => modal("核对后会签", form("确认同意", () =>
      send("vote", {version: d.version, choice: "agree"}), element("p", d.proposal))), "primary"));
    panel.append(button("要求修改议案", () => {
      const reason = Object.assign(element("textarea"), {required: true, maxLength: 320});
      modal("要求修改议案", form("确认提出异议", () => send("vote", {version: d.version, choice: "revise", reason: reason.value.trim()}),
        field("需要修改什么？", reason), element("p", "此说明对全体参与者可见，本轮同意票将清零。")));
    }));
  }
  if (d.receipt) {
    const r = d.receipt, details = element("details");
    details.append(element("summary", "全员已会签 · 查看回执"),
      element("p", "会签人 · " + r.reviewers.join("、")), element("p", "生效时间 · " + localDate(r.acceptedAt)),
      element("p", "议案版本 · " + r.version), element("p", "依据报告 · " + r.reportVersion));
    panel.append(details, decisionTaskPanel(report, path, key, send));
  }
  return panel;
}

viewActions.set("decision", jointPanel);
