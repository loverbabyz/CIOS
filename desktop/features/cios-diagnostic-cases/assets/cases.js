"use strict";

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
    tab: "goals", title: "诊断经验", validate: parts => isId(parts[1]) &&
      (parts.length === 2 || (parts.length === 4 && isId(parts[2]) && /^[a-f0-9]{64}$/.test(parts[3]))),
    render: casePageView
  });
}
