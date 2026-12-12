"use strict";

async function viewFileReport(id) {
  const report = await api(own("file-reports/" + id));
  const frame = element("iframe");
  frame.title = report.name + " 诊断报告";
  frame.setAttribute("sandbox", "");
  frame.srcdoc = report.html;
  const save = element("a", "保存 HTML 文件", "secondary");
  save.download = report.name + ".html";
  const url = URL.createObjectURL(new Blob([report.html], {type: "text/html;charset=utf-8"}));
  save.href = url;
  const expand = button("最大化", () => {
    const full = dialog.classList.toggle("report-maximized");
    expand.textContent = full ? "还原大小" : "最大化";
    expand.setAttribute("aria-pressed", String(full));
  });
  expand.setAttribute("aria-pressed", "false");
  const zoom = select("文字大小", [100, 125, 150, 200].map(n => ({id: String(n), name: n + "%"})));
  zoom.options[0].remove();
  zoom.value = "100";
  const reader = element("div", undefined, "file-report-reader");
  reader.append(frame);
  zoom.onchange = () => {
    // Scale inside the document so pointer hit areas and text reflow stay aligned in the sandbox.
    const scale = Number(zoom.value) / 100;
    frame.srcdoc = scale === 1 ? report.html : report.html.replace(/<\/head>/i,
      "<style>html{zoom:" + scale + "}</style></head>");
  };
  const panel = element("div", undefined, "file-report-panel");
  panel.append(actions(expand, field("缩放", zoom), save), reader);
  dialog.classList.remove("report-maximized");
  modal("HTML 诊断报告", panel, "file-report");
  dialog.addEventListener("close", () => URL.revokeObjectURL(url), {once: true});
}

function compareFileReports(reports) {
  const comparison = element("details");
  comparison.append(element("summary", "对照两份报告"));
  if (reports.length < 2) {
    comparison.append(element("p", "再分析一份日志，即可选择基线和复测报告。", "hint"));
    return comparison;
  }
  const byId = new Map(reports.map(report => [report.id, report]));
  const options = reports.map(report => ({id: report.id, name: report.name + " · " + localDate(report.finished) + (report.sceneName ? " · "+report.sceneName+" · "+(report.question || "自动回放") : "")}));
  const baseline = select("请选择基线报告", options), retest = select("请选择复测报告", options);
  const result = element("div");
  function render() {
    result.replaceChildren();
    const before = byId.get(baseline.value), after = byId.get(retest.value);
    if (!before || !after) return;
    if (before.id === after.id) {
      result.append(element("p", "请选择两份不同的报告。", "hint"));
      return;
    }
    const table = element("table", undefined, "diagnostic-comparison");
    table.setAttribute("aria-label", "诊断证据对照");
    const header = table.createTHead().insertRow();
    for (const label of ["核对项", "基线", "复测"]) {
      header.append(Object.assign(element("th", label), {scope: "col"}));
    }
    const body = table.createTBody();
    function addRow(label, value) {
      const tr = body.insertRow();
      tr.append(Object.assign(element("th", label), {scope: "row"}));
      for (const report of [before, after]) tr.insertCell().textContent = value(report);
    }
    addRow("日志文件", r => r.name);
    addRow("分析 Agent", r => r.agent);
    if (before.sdkPlatforms || after.sdkPlatforms) {
      addRow("SDK 平台", r => r.sdkPlatforms?.join("、") || "此报告未记录");
      addRow("SDK 调用点记录", r => r.sdkRecordCount == null ? "此报告未记录" : String(r.sdkRecordCount));
    }
    if (before.sceneId || after.sceneId || before.question || after.question) {
      addRow("问题", r => r.question || "未指定");
      addRow("业务场景", r => r.sceneName ? r.sceneName + " · v" + r.sceneRevision : "未匹配");
      if (before.attemptCount!=null || after.attemptCount!=null) addRow("识别的业务片段",r=>r.attemptCount ?? "未记录");
      if (before.draftId || after.draftId) addRow("流程状态",r=>r.draftId ? "待确认草案试回放" : "已保存流程");
      addRow("问题对应步骤", r => r.focus || "未选定");
      addRow("问题步骤首次观测", r => r.focusFirst ? "L"+r.focusFirst.line+" · "+r.focusFirst.time : "未记录");
      if (before.sceneId && before.sceneId === after.sceneId && before.sceneRevision === after.sceneRevision && before.draftId === after.draftId) {
        for (const step of Object.keys(before.steps)) addRow(step, r => r.steps[step]);
      } else result.append(element("p","流程或版本不同，请分别查看各自的回放。","hint"));
    }
    addRow("识别事件数", r => r.events);
    addRow("观测分组数", r => r.sessions);
    addRow(before.sceneId || after.sceneId ? "全文件首次异常" : "首次异常", r => r.first ? r.first.label : (r.first === null ? "未定位到可引用异常" : "旧报告未记录此项"));
    addRow("原始位置与时间", r => r.first ? "L" + r.first.line + " · " + r.first.time : "—");
    addRow("判断依据", r => r.first ? r.first.detail : "—");
    const rules = [...new Set([...before.rules, ...after.rules])].sort();
    if (rules.length) {
      for (const rule of rules) addRow(rule, r => r.rules.includes(rule) ? "命中" : "未命中");
    } else addRow("候选规则", () => "未命中");
    if (before.digest && before.digest === after.digest) {
      result.append(element("p", "两份报告的 SHA-256 相同，分析的是同一份日志内容。", "hint"));
    }
    result.append(table, element("p", "请结合采集时段和提问范围判断变化。某项记录减少，还需核对复测是否覆盖了该步骤。", "hint"),
      actions(button("打开基线原报告", () => viewFileReport(before.id)),
        button("打开复测原报告", () => viewFileReport(after.id))));
  }
  baseline.onchange = retest.onchange = render;
  comparison.append(field("基线报告", baseline), field("复测报告", retest), result);
  return comparison;
}

async function fileDiagnosis() {
  const {available, reports} = await api(own("file-reports"));
  const part = document.createDocumentFragment();
  if (available) {
    const file = Object.assign(element("input"), {type: "file", accept: ".log,.txt,.jsonl,.ndjson", required: true});
    const drop = field("拖入一个日志文件，或点击选择", file);
    drop.classList.add("log-drop");
    const question = Object.assign(element("textarea"), {maxLength:500, rows:2, placeholder:"例如：泊车为什么停止？"});
    const catalog = await api(own("file-scenarios"));
    const flow = select("自动匹配已启用流程",catalog.drafts.map(d=>({id:d.draftId,name:"草案试回放 · "+d.name+" · "+d.sample.name})));
    flow.required=false;
    const previous = reports.filter(r=>r.attemptCount);
    const prior = select("单独生成报告",previous.map(r=>({id:r.id,name:r.name+" · "+localDate(r.finished)+" · "+(r.draftId?"草案":"流程 v"+r.sceneRevision)})));
    prior.required=false;
    const keepNodes = Object.assign(element("input"), {type:"checkbox", checked:true});
    const sdk = Object.assign(element("input"), {type:"file", multiple:true, accept:".ts,.ets,.h,.hpp,.cpp,.cc,.c,.kt,.java,.swift,.m,.mm"});
    const sources = element("details");
    sources.append(element("summary","补充旧流程的源码摘录"), field("同版本 SDK 源文件",sdk),
      element("p","新流程已保存命中的源码行。旧流程可补选最初建索引的文件，系统会核对文件摘要。","hint"));
    let key;
    sdk.onchange = () => { if (file.files.length) key=crypto.randomUUID(); };
    keepNodes.onchange = () => { sources.hidden=!keepNodes.checked; if (file.files.length) key=crypto.randomUUID(); };
    prior.onchange = () => { if (file.files.length) key=crypto.randomUUID(); };
    flow.onchange = () => { if (file.files.length) key=crypto.randomUUID(); };
    question.oninput = () => { if (file.files.length) key = crypto.randomUUID(); };
    function selectFile(source) {
      let error = "";
      if (!source) error = "请一次拖入一个日志文件。";
      else if (!/\.(log|txt|jsonl|ndjson)$/i.test(source.name)) error = "请选择 .log、.txt、.jsonl 或 .ndjson 日志文件。";
      else if (!source.size || source.size > 16 * 1024 * 1024) error = "请选择非空、16 MiB 以内的日志文件。";
      if (error) file.value = "";
      key = error ? undefined : crypto.randomUUID();
      announce(error);
    }
    file.onchange = () => selectFile(file.files[0]);
    drop.ondragover = event => {
      if (!event.dataTransfer.types.includes("Files")) return;
      event.preventDefault();
      event.stopPropagation();
      event.dataTransfer.dropEffect = "copy";
      drop.classList.add("drag-active");
    };
    drop.ondragleave = event => {
      if (!drop.contains(event.relatedTarget)) drop.classList.remove("drag-active");
    };
    drop.ondrop = event => {
      event.preventDefault();
      event.stopPropagation();
      drop.classList.remove("drag-active");
      const files = event.dataTransfer.files;
      if (files.length === 1) file.files = files;
      selectFile(files.length === 1 ? files[0] : null);
    };
    const submit = form("开始分析", async () => {
      const source = file.files[0];
      const requestId = key;
      if (!source || !requestId) throw Error("请先选择日志文件。");
      const reader = new FileReader();
      const data = await new Promise((resolve, reject) => {
        reader.onload = () => resolve(reader.result.split(",")[1]);
        reader.onerror = () => reject(Error("读取文件失败，请重新选择。"));
        reader.readAsDataURL(source);
      });
      announce("正在匹配日志格式、分析事件并重放核对…");
      const selected = keepNodes.checked ? [...sdk.files] : [];
      if (selected.length>6 || selected.some(f=>f.size>512*1024) || selected.reduce((n,f)=>n+f.size,0)>2*1024*1024)
        throw Error("最多选择 6 份源码，每份 512 KiB 以内，总计 2 MiB 以内。");
      const evidenceSources = await Promise.all(selected.map(readSceneFile));
      const result = await api(own("file-reports"), {includeNodeEvidence:keepNodes.checked, evidenceSources, requestId, name: source.name, question:question.value.trim(), ...(flow.value ? {draftId:flow.value} : {}), ...(prior.value ? {priorReportId:prior.value} : {}), data});
      if (result.state === "unmatched") throw Error("未识别支持的数字钥匙 SDK 记录。请选择含时间、模块和消息的 Android、HarmonyOS 或 iOS 原始日志，或 dkra-event/1 JSONL。");
      if (result.state !== "complete") {
        const errors = {REFERENCE_MISMATCH:"所选源码与本次匹配流程的文件摘要不一致。请选取建索引时的文件。", DIFFERENT_INPUT:"请重新选择与前次报告 SHA-256 相同的故障日志。", DIFFERENT_SCENE:"前后报告需要匹配同一个可按次回放的场景。", DRAFT_NEEDS_REVIEW:"请先核对草案的起点、正常步骤和完成回调。", REPORT_RENDER_FAILED: "证据已分析，HTML 渲染失败，请检查离线报告组件后重试。",
          INVALID_INPUT: "日志格式不完整，请检查记录格式。", TIMEOUT: "分析超时，请选取故障时段的完整日志。",
          INVALID_OUTPUT: "报告超出大小限制，请选取故障时段。", PACKAGE_UNAVAILABLE: "请先安装企业域的 Digital Key 0.5.0。"};
        throw Error(errors[result.error] || (result.state === "mismatch" ? "重放结果不一致，未生成报告。" : "诊断未完成，请检查组件和运行环境。"));
      }
      if (!submit.isConnected) return;
      await finish("file-diagnosis", "分析完成，已生成私人 HTML 报告。");
      await viewFileReport(result.id);
    }, drop, ...(previous.length ? [field("对比前次诊断（选填）",prior)] : []), ...(catalog.drafts.length ? [field("回放流程",flow)] : []), field("遇到了什么问题？（选填）",question), field("保留节点证据（前后各两行原文与源码摘录随报告导出）",keepNodes), sources, element("p", "支持数字钥匙 SDK 文本日志和 dkra-event/1 JSONL，最大 16 MiB。仅在本机处理。", "hint"));
    part.append(submit, fileSceneManager(catalog));
  } else part.append(empty("此账号没有 Digital Key 0.5.0 调用许可。请使用获准的分析账号。"));
  const history = section("我的诊断报告");
  if (reports.length) history.append(compareFileReports(reports));
  for (const r of reports) {
    const summary = r.sceneName ? r.sceneName + " · " + (r.question || "自动回放") : r.sdkPlatforms ? r.sdkPlatforms.join("、") + " · " + r.sdkRecordCount + " 条 SDK 调用点记录 · " +
      (r.first?.label || "未匹配到异常") : r.events + " 个事件 · " + (r.rules.join("、") || "未命中候选规则");
    history.append(row(r.name, localDate(r.finished) + " · " + r.agent + " · " + (r.draftId ? "草案试回放 · " : "") + summary,
      button("查看 HTML 报告", () => viewFileReport(r.id))));
  }
  if (!reports.length) history.append(empty("还没有文件诊断报告。"));
  part.append(history);
  return part;
}

if (viewHost.data.domain === "enterprise") {
  pages.set("file-diagnosis", {
    label: "日志诊断", description: "选择文件，按内容匹配诊断 Agent，生成可保存的 HTML 报告。",
    async visible() {
      const access = await api(own("file-reports/access"));
      return access.canAnalyze || access.hasReports;
    },
    home() {
      const files = section("日志诊断与报告");
      files.append(...pageLinks("file-diagnosis", "进入日志诊断"));
      return files;
    },
    render: fileDiagnosis
  });
}
