"use strict";

const outcomeLabels = {collecting: "等待成员提交", blocked: "存在阻碍", complete: "全员已提交完成结论"};
const seatLabels = {pending: "待提交", blocked: "有阻碍", ready: "已完成", unavailable: "成员或证据已失效"};
const metricLabels = {value: "结果", eventCount: "事件数", sessionCount: "会话数"};
const own = part => "/api/spaces/" + space + "/" + part;
const goalPath = (g, m) => "/api/groups/" + g + "/missions" + (m ? "/" + m : "");
let renderId = 0;
const route = () => location.hash.slice(1) || "goals";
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
  if (location.hash === "#" + key) return draw();
  location.hash = key;
}
async function finish(key, message) {
  if (dialog.open) dialog.close();
  history.replaceState(null, "", "#" + key);
  await draw(message);
}

function newSpace() {
  const name = input(100);
  modal("创建协作空间", form("创建空间", async () => {
    await api("/api/groups", {name: name.value.trim()});
    await finish("spaces", "空间已创建。");
  }, field("空间名称", name)));
}
function invite(g) {
  const address = input(36);
  modal("邀请加入空间", form("发送邀请", async () => {
    await api(groupPath(g) + "/members", {address: address.value.trim()});
    await finish("spaces", "邀请已送达。");
  }, field("对方的邀请地址", address)));
}
async function spacesView() {
  const content = document.createDocumentFragment();
  const mine = section("我的邀请地址");
  const code = Object.assign(element("input"), {readOnly: true, value: space});
  mine.append(field("交给本域的空间创建者", code));
  content.append(mine);
  const {invitations} = await api("/api/invitations");
  for (const i of invitations) content.append(row(i.name, "来自 " + i.inviter, button("接受邀请", async () => {
    await api("/api/groups/" + i.group + "/members/" + i.membership + "/accept", {});
    await draw("已加入空间。");
  })));
  for (const g of await groups()) {
    const block = section(g.name);
    const {members} = await api(groupPath(g) + "/members");
    block.append(element("p", members.map(m => m.username + (m.accepted ? "" : "（待接受）")).join("、")));
    if (g.isOwner) block.append(button("邀请成员", () => invite(g)));
    content.append(block);
  }
  return content;
}

async function newGoal(g, withModel = false, initialGoal = "") {
  const {members} = await api(groupPath(g) + "/members");
  const peers = members.filter(m => m.accepted && m.id !== g.membership);
  if (!peers.length) {
    const block = element("div");
    block.append(empty("需要另一位已接受邀请的成员。"), button("管理空间", () => finish("spaces")));
    modal("选择参与者", block);
    return;
  }
  const title = input(160);
  title.value = initialGoal;
  const days = Object.assign(element("input"), {type: "number", required: true, value: "7", min: "1", max: "30"});
  const roster = element("fieldset", undefined, "slot-editor");
  roster.append(element("legend", "参与者（你也会加入）"));
  const boxes = peers.map(member => {
    const checkbox = Object.assign(element("input"), {type: "checkbox", value: member.id});
    const label = element("label", undefined, "member-check");
    label.append(checkbox, document.createTextNode(member.username));
    roster.append(label);
    return checkbox;
  });
  const requestId = crypto.randomUUID();
  modal(withModel ? "用自然语言规划目标" : "发起协作目标", form(withModel ? "生成分工草案" : "创建目标", async () => {
    const participants = boxes.filter(b => b.checked).map(b => b.value);
    if (!participants.length || participants.length > 11) throw Error("请选择 1 至 11 位其他成员。");
    if (withModel) {
      if (participants.length > 3) throw Error("每份模型计划支持 2 至 4 人（含你）。");
      const goal = title.value.trim();
      announce("模型正在拆解目标…");
      const draft = await api(groupPath(g) + "/plans/preview", {goal, participants});
      const names = [username, ...participants.map(id => peers.find(m => m.id === id).username)];
      const list = element("ol");
      draft.steps.forEach((s, i) => {
        const item = element("li");
        item.append(element("strong", names[i] + " · " + s.task), element("p", "验收标准 · " + s.criterion));
        list.append(item);
      });
      const acceptance = select("选择验收方式", [{id: "organizer", name: "发起人签收"}, {id: "unanimous", name: "全员会签行动议案"}]);
      acceptance.value = "organizer";
      modal("核对分工草案", form("确认发布计划", async () => {
        const result = await api(groupPath(g) + "/plans/publish", {ticket: draft.ticket, days: days.value, requestId,
          ...(acceptance.value === "unanimous" ? {acceptance: "unanimous"} : {})});
        await finish("mission/" + g.id + "/" + result.id);
      }, element("p", goal), element("p", draft.model), list, field("验收方式", acceptance),
      element("p", "发布后，参与者各自选择资料并授权。此草案 15 分钟内有效。")));
      return;
    }
    const result = await api(goalPath(g.id), {title: title.value.trim(), participants, days: days.value, requestId});
    await finish("mission/" + g.id + "/" + result.id);
  }, field(withModel ? "你希望大家一起完成什么？" : "目标名称", title), roster, field("报告有效天数（1–30）", days),
  element("p", "只有本次点名的成员可查看目标和主动提交的内容。", "hint")));
}
function diagnosisForm(getGroup, allTools = false) {
  const goal = input(160);
  goal.placeholder = allTools ? "例如：核对发布变更和测试结果，同时从手机钥匙连接日志中找出超时线索。" : "请从手机钥匙的连接日志中找出超时线索。";
  let operation;
  return form(allTools ? "分发协作目标" : "提交诊断目标", async () => {
    const group = getGroup(), text = goal.value.trim(), view = renderId;
    if (!group || !text) throw Error("请选择协作空间并填写目标。");
    if (!operation || operation.group !== group.id || operation.text !== text)
      operation = {group: group.id, text, requestId: crypto.randomUUID()};
    announce("分发 Agent 正在匹配工具和有调用许可的成员…");
    const result = await api(groupPath(group) + (allTools ? "/capabilities/dispatch" : "/diagnoses/dispatch"), {goal: text, requestId: operation.requestId});
    if (!goal.isConnected || view !== renderId || (goal.closest("dialog") && !dialog.open)) return;
    if (!result.id) {
      const reasons = {unsupported: "当前工具支持从数字钥匙连接日志核对 BLE 事件。",
        unavailable: "企业域尚未登记 Digital Key 0.5.0。", "no-analyst": "组内尚无其他成员持有 Digital Key 0.5.0 调用许可。"};
      return announce(result.message || reasons[result.reason]);
    }
    await finish("mission/" + group.id + "/" + result.id, "目标已分发。");
  }, field(allTools ? "协作目标" : "诊断目标", goal), element("p", allTools ?
    "调度器按目标匹配本空间启用的 Agent 并派发分工。资料由持有人逐次授权。" :
    "分析员授权日志后，验证 Agent 独立复算，再由你签收。", "hint"));
}
function dispatchDiagnosis(g) {
  modal("三个 Agent 协作诊断", diagnosisForm(() => g));
}

async function newDiagnosis(g) {
  const {members} = await api(groupPath(g) + "/members");
  const peers = members.filter(m => m.accepted && m.id !== g.membership);
  if (!peers.length) return modal("邀请日志分析员", actions(empty("请先邀请一位成员加入空间。"),
    button("管理空间", () => finish("spaces"))));
  const goal = input(160);
  goal.placeholder = "例如：请从手机钥匙的连接记录里找出超时线索。";
  const analyst = select("选择分析员", peers.map(m => ({id: m.id, name: m.username})));
  if (peers.length === 1) analyst.value = peers[0].id;
  modal("用自然语言发起诊断", form("让 Agent 选择能力", async () => {
    const text = goal.value.trim(), member = analyst.value, view = renderId;
    announce("模型正在核对目标与可用能力…");
    const draft = await api(groupPath(g) + "/diagnoses/preview", {goal: text, analyst: member});
    if (!dialog.open || !dialog.contains(goal) || view !== renderId) return;
    if (!draft.match) return announce(draft.reason === "unsupported" ?
      "未匹配可用能力。请说明要从数字钥匙或 BLE 连接记录中核对什么。" : "企业域尚未登记所需的组件版本。");
    const requestId = crypto.randomUUID();
    modal("核对诊断计划", form("发送给分析员授权", async () => {
      const m = await api(groupPath(g) + "/diagnoses/publish", {ticket: draft.ticket, requestId});
      await finish("mission/" + g.id + "/" + m.id, "已送达分析员，等待本人选择日志并授权。");
    }, element("p", text), row("Agent 选用 Digital Key BLE Reliability Agent · " + draft.version,
      draft.model), row("日志分析员", peers.find(m => m.id === member).username),
    row("复核人", username), element("p", "分析员同意后，组件读取一份日志并交付事件数、会话数和候选规则及等级。目标有效期为 7 天。")));
  }, field("诊断目标", goal), field("日志分析员", analyst), element("p", "你将复核这份报告。请在目标里描述问题，日志由分析员在自己的空间选择。")));
}

async function authorizeDiagnosis(report, path, key, mine) {
  const notes = [];
  const source = select("选择输入", [{id: "example", name: "随包合成日志 · 连接开始与超时"}]);
  if (report.retest) source.add(new Option("随包复测日志 · 仅连接开始", "example-start"));
  source.value = mine.recheckRequest || report.retest ? "" : "example";
  const load = button("选择我的私人日志", async () => {
    const inputs = await savedInputs();
    if (!load.isConnected || !dialog.open) return;
    if (!inputs.length) return announce("还没有已保存的私人输入，可以使用随包合成日志。");
    const known = new Set(notes.map(note => note.id));
    for (const r of inputs.filter(r => !known.has(r.id))) {
      notes.push(r);
      source.add(new Option(r.name, r.id));
    }
    if (!known.has(source.value)) source.value = "";
    source.dispatchEvent(new Event("change"));
    load.remove();
    source.focus();
  });
  modal("授权本次日志诊断", form("同意分析并交付摘要", async event => {
    const formNode = event.currentTarget;
    const run = await api(path + "/diagnosis/authorize", {revision: mine.revision, input: source.value,
      consent: report.diagnosis.agents ? "analyze-replay-and-share-v1" : "analyze-and-share-findings-v1"});
    if (!dialog.open || !dialog.contains(formNode)) return;
    if (run.status !== "succeeded") {
      await finish(key, run.error === "EVIDENCE_MISMATCH" ? "验证 Agent 未通过，已退回补证。" :
        run.error === "INVALID_INPUT" ? "日志格式不符。请重新选择 dkra-event/1 合成日志。" :
        run.status === "running" ? "诊断正在执行，请稍后刷新报告。" : "诊断未完成，请检查输入后重试。");
      return;
    }
    await finish(key, "诊断摘要已交给 " + report.organizer + " 复核。");
  }, ...(mine.recheckRequest ? [row(report.diagnosis.agents?.status === "mismatch" ? "验证 Agent 要求补证" : "复核人要求补充", mine.recheckRequest)] : []),
  ...(report.diagnosis.agents ? [row("授权分析 Agent 与验证 Agent", "两者仅使用本次选择的日志。验证 Agent 核对原始证据行，并在新的隔离进程复算同一版本。")] : []),
  ...(report.retest ? [element("p", "本次授权仅用于这轮复测。签收后，你与复核人可对照两轮仍有效的共享摘要。")] : []),
  privateInputField("本次日志", source, notes), load, row("允许 Digital Key " + report.diagnosis.version + " 读取所选日志",
    "随包样例会保存到你的私人空间。"), row("交给 " + report.organizer, "事件数、会话数、候选规则编号和等级，以及组件版本、摘要和完成时间。原始日志和证据行保存在你的私人空间。")));
}

async function memberInbox(showEmpty = false) {
  const {items} = await api(own("mission-inbox"));
  const inbox = section("需要我处理");
  if (!items.length) {
    if (!showEmpty) return document.createDocumentFragment();
    inbox.append(empty("目前没有需要你处理的协作事项。"));
  }
  for (const i of items) inbox.append(row(i.title, i.actionLabel,
    button("去处理", () => navigate("mission/" + i.group + "/" + i.mission))));
  return inbox;
}

async function openNativeChat(groupId, body = {}) {
  const {chat} = await api("/api/groups/" + groupId + "/desktop-chats", body);
  location.hash = "chat/" + chat;
}

async function deskView() {
  const part = document.createDocumentFragment();
  const [all, inbox] = await Promise.all([groups(), memberInbox(true)]);
  const enterprise = document.body.dataset.domain === "enterprise";
  const composer = section(enterprise ? "发起 Agent 诊断或发布核对" : "规划家庭协作");
  composer.classList.add("desk-composer");
  if (!all.length) {
    composer.append(empty("先创建或加入一个协作空间。"), button("管理空间", () => navigate("spaces")));
  } else {
    const chooser = select("请选择", all);
    if (all.length === 1) {
      chooser.value = all[0].id;
      composer.append(element("p", all[0].name, "desk-space"));
    } else composer.append(field("协作空间", chooser));
    const current = () => all.find(g => g.id === chooser.value);
    if (document.body.dataset.nativeChat) {
      composer.append(button("打开原生协作对话", async () => {
        const group = current();
        if (!group) throw Error("请先选择协作空间。");
        await openNativeChat(group.id);
      }), element("p", "每条对话跟进一个目标；发起其他目标时请另开对话。私人资料由成员逐次授权，目标文字保存在桌面对话历史中。", "hint"));
    }
    if (enterprise) composer.append(diagnosisForm(current, true));
    else {
      const goal = input(160);
      goal.placeholder = "例如：一起安排下周家庭采购，分工并核对清单。";
      composer.append(form("选择参与成员", async () => {
        const group = current();
        if (!group || !goal.value.trim()) throw Error("请选择协作空间并填写目标。");
        await newGoal(group, true, goal.value.trim());
      }, field("协作目标", goal)));
    }
  }
  if (document.body.dataset.modelBridge) composer.append(button("协作模型授权", providerConsent));
  part.append(composer, inbox);
  return part;
}

async function goalsView() {
  const part = document.createDocumentFragment();
  part.append(await memberInbox());
  const all = await groups();
  if (!all.length) part.append(empty("先创建或加入协作空间。"), button("管理空间", () => navigate("spaces")));
  for (const g of all) {
    const block = section(g.name);
    block.append(actions(button("用大模型拆解目标", () => newGoal(g, true), "primary"),
      button("发起协作目标", () => newGoal(g))));
    if (document.body.dataset.domain === "enterprise") block.append(actions(
      button("三个 Agent 协作诊断", () => dispatchDiagnosis(g), "primary"),
      button("用自然语言发起诊断", () => newDiagnosis(g)), button("查询诊断经验", () => navigate("cases/" + g.id))));
    const {missions} = await api(goalPath(g.id));
    for (const m of missions) block.append(row(m.title, "发起人 " + m.organizer + " · " +
      (m.state === "open" ? "有效至 " + localDate(m.expiresAt) : m.state === "closed" ? "已关闭" : "已到期"),
      button("查看报告", () => navigate("mission/" + g.id + "/" + m.id))));
    if (!missions.length) block.append(empty("你还没有参与这个空间的协作目标。"));
    part.append(block);
  }
  return part;
}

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
    panel.append(button("运行我的组件", async () => {
      const {components} = await api("/api/components");
      const list = actions(...components.map(c => button(isBleDiagnostic(c) ? "Digital Key BLE 诊断 · 0.5.0" :
        c.manifest.metadata.id, () => invokeComponent(c, key, submitResult))));
      if (!components.length) list.append(empty("你还没有获准使用的组件，可以直接填写执行结果。"));
      modal("选择已授权组件", list);
    }), button("提交执行结果", () => submitResult(), "primary"));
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
  if (document.body.dataset.nativeChat) {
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
      if (ticket !== renderId || document.hidden || route() !== key) return;
      if (dialog.open) setTimeout(refresh, delay);
      else draw();
    };
    setTimeout(refresh, delay);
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
      if (components.some(isBleDiagnostic)) controls.append(button(mine.recheckRequest ? "补充日志并重新授权" : "选择日志并授权",
        () => authorizeDiagnosis(report, path, key, mine), "primary"));
      else controls.append(empty("你的企业账号需要 Digital Key 0.5.0 调用许可才能执行。"));
    }
    if (mine.privateRun) controls.append(button("查看我的私人诊断", () => diagnosticReport(mine.privateRun)));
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
  if (report.decision || (report.diagnosis && report.isOrganizer && report.receipt)) block.append(jointPanel(report, path, key));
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

function privateInputForm(saved, ...instructions) {
  const body = Object.assign(element("textarea"), {required: true, maxLength: 2000});
  return form("保存到我的空间", async () => {
    const text = body.value;
    if (!text.trim()) throw Error("请输入资料内容。");
    const {id} = await api(resources(), {text});
    if (dialog.open && body.isConnected) await saved({id, text, name: noteTitle(text)});
  }, ...instructions, field("私人输入（请使用合成资料）", body));
}

function createInput() {
  modal("保存私人输入", privateInputForm(() => finish("tools", "已保存，可以选择组件运行。")));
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
function isBleDiagnostic(component) {
  return component.manifest.spec.adapter === "dkra-events-macos/v1" && component.manifest.metadata.version === "0.5.0";
}

async function diagnosticReport(runId, submitResult) {
  const view = renderId;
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
  if (view === renderId) modal("我的 BLE 诊断报告", body);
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
    const submittedForm = event.currentTarget, view = renderId;
    const selected = source.value === "example" ? {example: "synthetic-ble"} : {resource: source.value};
    const result = await api(own("components/" + component.id + "/runs"), {requestId: key, ...selected});
    if (diagnostic && (view !== renderId || !dialog.open || !dialog.contains(submittedForm))) return;
    if (result.status !== "succeeded") {
      if (result.status !== "running") key = crypto.randomUUID();
      throw Error(diagnostic && result.error === "INVALID_INPUT" ? "输入须为 dkra-event/1 格式的合成 JSONL 日志。" :
        (result.error || "运行尚未完成，请稍后重试。"));
    }
    await finish(returnTo, "组件已完成，证据只保存在你的空间。");
    if (diagnostic) await diagnosticReport(result.id, submitResult);
  }, field("私人输入", source), ...extra, element("p", "使用版本 " + component.manifest.metadata.version + "，结果先存入个人空间。")));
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

async function providerConsent() {
  const path = own("model-preference");
  const {available, selected} = await api(path);
  if (!available && !selected?.name.startsWith("DSH · ")) {
    announce("离线协作可直接发起。提供方由 CIOS 基座的「设置 → 模型」管理。");
    return;
  }
  const content = element("div");
  if (available) content.append(form("确认用于我发起的协作", async () => {
    await api(path, {use: "dsh", routeDigest: available.digest});
    await finish("desk", "已保存本账号的模型授权。");
  }, element("p", available.name), element("p", "你的新目标可发送给这个提供方。每位成员仍需单独授权发送所选的私人输入。")));
  if (selected?.name.startsWith("DSH · ")) content.append(button("撤销我的提供方授权", async () => {
    await api(path, {use: "offline"});
    await finish("desk", "已撤销本账号的提供方授权。");
  }));
  modal("协作模型授权", content);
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
  if (document.body.dataset.domain === "enterprise") part.append(await releaseRolePanel());
  return part;
}

function pluginInstall(group, manifest) {
  if (!manifest || typeof manifest !== "object" || !Array.isArray(manifest.steps) || !Array.isArray(manifest.triggers))
    throw Error("请选择包含触发词和成员分工的 CIOS Agent 清单。");
  const steps = element("ol");
  for (const s of manifest.steps) steps.append(element("li", s.task + " · " + s.criterion));
  modal("安装 Agent 插件", form("确认安装", async () => {
    await api(groupPath(group) + "/agent-plugins", {manifest: JSON.stringify(manifest)});
    await finish("agents", "已安装。启用后调度器可向这个 Agent 派发新目标。");
  }, row(manifest.name, manifest.id + " · " + manifest.version), element("p", manifest.description),
  row("触发词", manifest.triggers.join("、")), steps, element("p", "每位成员需授权自己的输入。安装后由空间创建者启用。")));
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
      if (p.enabled) controls.push(button("发起目标", () => {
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
    }
    content.append(block);
  }
  return content;
}

const pages = {desk: ["工作台首页", deskView], goals: ["协作目标", goalsView], agents: ["Agent 插件", pluginsView],
  tools: ["我的能力", toolsView], spaces: ["空间与成员", spacesView]};
async function draw(message = "") {
  if (location.hash === "#models") {
    history.replaceState(null, "", "#desk");
    message = "模型配置已移至 CIOS 基座的「设置 → 模型」。";
  }
  const ticket = ++renderId, key = route(), parts = key.split("/");
  if (parts[0] === "chat" && document.body.dataset.nativeChat) {
    $("#notice").textContent = "正在打开桌面原生对话…";
    return;
  }
  const report = parts.length === 3 && parts[0] === "mission" &&
    parts.slice(1).every(s => /^[a-f0-9-]{36}$/.test(s));
  const casePage = document.body.dataset.domain === "enterprise" && parts[0] === "cases" &&
    /^[a-f0-9-]{36}$/.test(parts[1]) && (parts.length === 2 || (parts.length === 4 &&
      /^[a-f0-9-]{36}$/.test(parts[2]) && /^[a-f0-9]{64}$/.test(parts[3])));
  const tab = report || !Object.hasOwn(pages, key) ? "goals" : key;
  $("#notice").textContent = message;
  $("#title").textContent = casePage ? "诊断经验" : report ? "协作报告" : pages[tab][0];
  $("#description").textContent = report ? "团队 Agent 按成员当前授权汇总进展。" : "";
  $("#content").replaceChildren();
  $("nav").replaceChildren(...Object.entries(pages).map(([id, [label]]) => {
    const b = button(label, () => navigate(id), "");
    if (id === tab) b.setAttribute("aria-current", "page");
    return b;
  }));
  $("#action").replaceChildren(tab === "spaces" ? button("创建协作空间", newSpace) :
    tab === "tools" ? button("保存私人输入", createInput) : button(casePage || tab === "desk" || tab === "agents" ? "刷新页面" : report ? "刷新报告" : "刷新目标", () => draw()));
  try {
    const body = casePage ? await casePageView(parts, ticket) :
      report ? await reportView(parts[1], parts[2], ticket) : await pages[tab][1]();
    if (ticket === renderId) $("#content").replaceChildren(body);
  } catch (err) { if (ticket === renderId) announce(err.message); }
}
async function startWorkbench() {
  if (!await startSession()) return;
  window.addEventListener("hashchange", () => { if (dialog.open) dialog.close(); draw(); });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      ++renderId;
      if (dialog.open) dialog.close();
      $("#content").replaceChildren();
    } else draw();
  });
  await draw();
}
startWorkbench().catch(err => announce(err.message));
