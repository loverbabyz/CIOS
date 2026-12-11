"use strict";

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

async function diagnosisActions(group) {
  let catalog;
  try { catalog = await api(groupPath(group) + "/agent-plugins"); }
  catch (error) { if (error.status === 404) return null; throw error; }
  const agent = catalog.plugins.find(p => p.id === "digital-key-diagnosis");
  const dispatch = viewActions.get("dispatchForm");
  if (!agent || !dispatch) return null;
  const history = button("查询诊断经验", () => navigate("cases/" + group.id));
  if (!agent.enabled || !agent.canDispatch) return actions(history);
  return actions(button("三个 Agent 协作诊断", () => modal("三个 Agent 协作诊断", dispatch(() => group, {
    agent: {agentId: agent.id, agentVersion: agent.version}, label: "诊断目标", submit: "提交诊断目标",
    placeholder: "请从手机钥匙的连接日志中找出超时线索。",
    hint: "分析员授权日志后，验证 Agent 独立复算，再由你签收。"
  })), "primary"), button("用自然语言发起诊断", () => newDiagnosis(group)),
  history);
}

async function casePageView(parts, ticket) {
  const group = parts[1], path = "/api/groups/" + group + "/diagnoses/cases/";
  if (parts.length === 4) {
    const panel = section("引用依据");
    try {
      const source = await api(path + parts[2] + "/" + parts[3]);
      panel.append(element("h3", source.title), element("p", "复测签收 · " + localDate(source.acceptedAt)));
      for (const [label, data] of [["行动前", source.before], ["复测", source.after]]) {
        panel.append(row(label + " · " + data.eventCount + " 个事件、" + data.sessionCount + " 个会话", data.findings));
      }
      panel.append(row("会签行动", source.proposal), row("已验收的执行结果", source.result),
        actions(...(pages.has("goals") ? [button("查看行动前报告", () => navigate("mission/" + group + "/" + source.baseline)),
          button("查看复测报告", () => navigate("mission/" + group + "/" + source.mission))] : [])));
    } catch (error) {
      if (error.status !== 404) throw error;
      panel.append(empty("当前账号无法查看这份引用，或签收依据已失效。"));
    }
    panel.append(button("返回经验查询", () => navigate("cases/" + group)));
    return panel;
  }
  const groupInfo = (await groups()).find(g => g.id === group);
  if (!groupInfo) return empty("当前账号无法查看这个协作空间。");
  const panel = section(groupInfo.name), question = input(160), results = element("div");
  const choices = ["DKRA-IOS-001 在复测中还匹配吗？", "两轮各有多少事件和会话？", "当时采取了什么行动，提交了什么结果？"];
  question.placeholder = choices[0];
  results.setAttribute("aria-live", "polite");
  let searchRevision = 0;
  const search = form("查询案例", async () => {
    const turn = ++searchRevision;
    results.replaceChildren(element("p", "正在理解问题并核对签收依据…"));
    try {
      const response = await api(path + "search", {question: question.value.trim()});
      if (turn !== searchRevision || ticket !== revision()) return;
      results.replaceChildren();
      if (response.intent === "unsupported") return results.append(empty("这个问题超出可查询的案例事实。可以问候选规则、事件与会话数或已验收的行动。"));
      const labels = {rules: "候选规则", counts: "事件与会话数", action: "行动与结果"};
      results.append(element("h3", labels[response.intent] + (response.rule ? " · " + response.rule : "")));
      if (!response.cases.length) return results.append(empty("当前没有符合条件且仍可查看的已签收复测案例。"));
      for (const c of response.cases) {
        const card = element("article");
        card.append(element("h4", c.title), element("p", "复测签收 · " + localDate(c.acceptedAt)));
        for (const line of c.answer.split("\n")) card.append(element("p", line));
        card.append(button("查看案例依据", () => navigate("cases/" + group + "/" + c.mission + "/" + c.citation)));
        results.append(card);
      }
    } catch (error) {
      if (turn === searchRevision && ticket === revision()) {
        results.replaceChildren(empty(error.status === 400 ? "请使用一个完整的候选规则编号，或只输入问题。" : error.message));
      }
    }
  }, field("想从已签收的复测案例中查什么？", question));
  question.addEventListener("input", () => { ++searchRevision; results.replaceChildren(); });
  panel.append(element("p", "按复测签收时间返回最近五个匹配案例。可在问题中加入一个完整规则编号，筛选行动前或复测时匹配的记录。"),
    search, actions(...choices.map(q => button(q, () => { question.value = q; search.requestSubmit(); }))), results);
  return panel;
}

if (viewHost.data.domain === "enterprise") {
  details.set("cases", {
    groupActions: diagnosisActions, tab: "goals", title: "诊断经验", validate: parts => isId(parts[1]) &&
      (parts.length === 2 || (parts.length === 4 && isId(parts[2]) && /^[a-f0-9]{64}$/.test(parts[3]))),
    render: casePageView
  });
}
