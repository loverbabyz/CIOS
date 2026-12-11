"use strict";

const outcomeLabels = {collecting: "等待成员提交", blocked: "存在阻碍", complete: "全员已提交完成结论"};
const seatLabels = {pending: "待提交", blocked: "有阻碍", ready: "已完成", unavailable: "成员或证据已失效"};
const goalPath = (g, m) => "/api/groups/" + g + "/missions" + (m ? "/" + m : "");
async function newGoal(g, withModel = false, initialGoal = "") {
  const {members} = await api(groupPath(g) + "/members");
  const peers = members.filter(m => m.accepted && m.id !== g.membership);
  if (!peers.length) {
    const block = element("div");
    block.append(empty("需要另一位已接受邀请的成员。"), ...pageLinks("spaces", "管理空间"));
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
    const group = getGroup(), text = goal.value.trim(), view = revision();
    if (!group || !text) throw Error("请选择协作空间并填写目标。");
    if (!operation || operation.group !== group.id || operation.text !== text)
      operation = {group: group.id, text, requestId: crypto.randomUUID()};
    announce("分发 Agent 正在匹配工具和有调用许可的成员…");
    const result = await api(groupPath(group) + (allTools ? "/capabilities/dispatch" : "/diagnoses/dispatch"), {goal: text, requestId: operation.requestId});
    if (!goal.isConnected || view !== revision() || (goal.closest("dialog") && !dialog.open)) return;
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
    ...pageLinks("spaces", "管理空间")));
  const goal = input(160);
  goal.placeholder = "例如：请从手机钥匙的连接记录里找出超时线索。";
  const analyst = select("选择分析员", peers.map(m => ({id: m.id, name: m.username})));
  if (peers.length === 1) analyst.value = peers[0].id;
  modal("用自然语言发起诊断", form("让 Agent 选择能力", async () => {
    const text = goal.value.trim(), member = analyst.value, view = revision();
    announce("模型正在核对目标与可用能力…");
    const draft = await api(groupPath(g) + "/diagnoses/preview", {goal: text, analyst: member});
    if (!dialog.open || !dialog.contains(goal) || view !== revision()) return;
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
  await viewHost.openChat(chat);
}

async function deskView() {
  const part = document.createDocumentFragment();
  const [all, inbox] = await Promise.all([groups(), memberInbox(true)]);
  const enterprise = viewHost.data.domain === "enterprise";
  if (enterprise && pages.has("file-diagnosis")) {
    const files = section("分析日志文件");
    files.append(element("p", "选择本机日志，生成自己的 HTML 诊断报告。"), ...pageLinks("file-diagnosis", "进入日志诊断"));
    part.append(files);
  }
  const composer = section(enterprise ? "发起多人协作" : "规划家庭协作");
  composer.classList.add("desk-composer");
  if (!all.length) {
    composer.append(empty("先创建或加入一个协作空间。"), ...pageLinks("spaces", "管理空间"));
  } else {
    const chooser = select("请选择", all);
    if (all.length === 1) {
      chooser.value = all[0].id;
      composer.append(element("p", all[0].name, "desk-space"));
    } else composer.append(field("协作空间", chooser));
    const current = () => all.find(g => g.id === chooser.value);
    if (viewHost.data.nativeChat) {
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
  if (viewHost.data.modelBridge) composer.append(button("协作模型授权", providerConsent));
  part.append(composer, inbox);
  return part;
}

async function goalsView() {
  const part = document.createDocumentFragment();
  part.append(await memberInbox());
  const all = await groups();
  if (!all.length) part.append(empty("先创建或加入协作空间。"), ...pageLinks("spaces", "管理空间"));
  for (const g of all) {
    const block = section(g.name);
    block.append(actions(button("用大模型拆解目标", () => newGoal(g, true), "primary"),
      button("发起协作目标", () => newGoal(g))));
    if (viewHost.data.domain === "enterprise") block.append(actions(
      button("三个 Agent 协作诊断", () => dispatchDiagnosis(g), "primary"),
      button("用自然语言发起诊断", () => newDiagnosis(g)), ...(details.has("cases") ? [button("查询诊断经验", () => navigate("cases/" + g.id))] : [])));
    const {missions} = await api(goalPath(g.id));
    for (const m of missions) block.append(row(m.title, "发起人 " + m.organizer + " · " +
      (m.state === "open" ? "有效至 " + localDate(m.expiresAt) : m.state === "closed" ? "已关闭" : "已到期"),
      button("查看报告", () => navigate("mission/" + g.id + "/" + m.id))));
    if (!missions.length) block.append(empty("你还没有参与这个空间的协作目标。"));
    part.append(block);
  }
  return part;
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

pages.set("desk", {label: "工作台首页", render: deskView});
pages.set("goals", {label: "协作目标", render: goalsView, refresh: "刷新目标"});
