"use strict";

function editFileScenario(scene) {
  const text = (value, area=false) => Object.assign(element(area ? "textarea" : "input"), {value, required:true});
  const name = text(scene?.name || ""), moduleName = text(scene?.module || "");
  const platform = select("请选择平台", ["HarmonyOS","Android"].map(id=>({id,name:id})));
  platform.value = scene?.platform || "HarmonyOS";
  const steps = text(scene?.steps.map(s=>s.label+" | "+s.event).join("\n") || "", true);
  steps.rows = 6;
  steps.placeholder = "每行一个步骤，如：检查结果 | onCheckResult";
  const missing = text(scene?.missing || "", true);
  const version = Object.assign(element("input"), {value:scene?.sourceVersion || ""});
  const source = Object.assign(element("input"), {type:"file", multiple:true, accept:".ts,.ets,.h,.hpp,.cpp,.cc,.c,.kt,.java,.swift,.m,.mm"});
  const enabled = Object.assign(element("input"), {type:"checkbox",checked:scene?.enabled ?? true});
  const editor = form("保存标准流程", async () => {
    const flow = steps.value.split(/\r?\n/).filter(s=>s.trim()).map(line=>{
      const cols = line.split("|").map(s=>s.trim());
      if (cols.length !== 2 || !cols[0] || !/^[A-Za-z_]\w{0,63}$/.test(cols[1])) throw Error("每行请填写步骤名称、竖线和一个 SDK 调用点。");
      return {label:cols[0],event:cols[1]};
    });
    const data = {id:scene?.id || crypto.randomUUID(), revision:scene?.revision || 0, name:name.value.trim(),
      platform:platform.value, module:moduleName.value.trim(), steps:flow, missing:missing.value.trim(),enabled:enabled.checked};
    if (source.files.length) {
      if (!version.value.trim()) throw Error("请填写所选参考源码的版本或提交。");
      if (source.files.length > 6 || [...source.files].some(f=>f.size>512*1024) ||
          [...source.files].reduce((sum,f)=>sum+f.size,0)>2*1024*1024) throw Error("最多选择 6 份源码，每份 512 KiB 以内，总计 2 MiB 以内。");
      data.version = version.value.trim();
      data.sources = await Promise.all([...source.files].map(readSceneFile));
    }
    await api(own("file-scenarios"), data);
    dialog.close();
    await finish("file-diagnosis","已保存场景流程。新报告将使用该版本。");
  },field("场景名称",name),field("SDK 平台",platform),field("日志模块",moduleName),field("标准流程（步骤名称 | 调用点）",steps),
     field("定位根因还需要的证据",missing),field("参考源码版本或提交",version),field("参考源码与错误码文件",source),
     element("p","选入回调实现、错误码枚举和释义文件。仅在本机建立索引。修改平台、模块或步骤后请重新选入源码。","hint"),
     field("启用此场景",enabled));
  modal(scene?"编辑业务场景":"新增业务场景",editor);
}

async function readSceneFile(file) {
  const data = await new Promise((resolve,reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.split(",")[1]);
    reader.onerror = () => reject(Error("读取文件失败，请重新选择。"));
    reader.readAsDataURL(file);
  });
  return {name:file.name, data};
}

function supplementFlowDraft(draft, roles) {
  const sample = Object.assign(element("input"),{type:"file",accept:".log,.txt",required:true});
  const version = input(128), basis = input(240);
  version.placeholder="填写样本对应的参考版本";
  basis.placeholder="例如：测试包构建号与 SDK 提交的对应记录";
  const kind = select("选择补充样本来源",[{id:"normal",name:"真实正常日志"},{id:"synthetic",name:"合成验收样本"}]);
  const editor = form("核对样本与源码",async()=>{
    const file=sample.files[0];
    if (!file?.size || file.size>16*1024*1024) throw Error("请选择 16 MiB 以内的正常日志。");
    const result=await api(own("file-scenarios/drafts/"+draft.draftId+"/check"),{roles,evidenceRevision:draft.evidenceRevision,
      sampleName:file.name,sample:(await readSceneFile(file)).data,sampleKind:kind.value,version:version.value.trim(),versionBasis:basis.value.trim()});
    if(result.issue) throw Error(result.issue);
    if (!editor.isConnected) return;
    await finish("file-diagnosis","样本核对已保存，正式流程仍待确认。");
    reviewFlowDraft(result);
  },element("p","草案已绑定 SDK 源码 · "+draft.version),field("补充的正常日志",sample),field("补充样本来源",kind),
    field("样本对应的 SDK 版本",version),field("版本核实依据",basis),element("p","核对后保留样本摘要、原始行与源码引用。更换样本会更新这份草案的核对结果。","hint"));
  const box=element("div");
  box.append(editor,button("返回草案",()=>reviewFlowDraft(draft)));
  modal("补充正常日志",box);
}

function reviewFlowDraft(draft) {
  const roleNames = {start:"起点",step:"正常步骤",success:"正常完成",pause:"暂停",resume:"恢复",stop:"提前停止",cancel:"取消调用",ignore:"忽略"};
  const roleOptions = Object.entries(roleNames).map(([id,name])=>({id,name}));
  const controls = new Map();
  const decide = own("file-scenarios/drafts/"+draft.draftId);
  const selectedRoles = () => Object.fromEntries([...controls].map(([event,control])=>[event,control.value]));
  const rows = draft.candidates.map(candidate => {
    const choice = select("选择步骤作用",roleOptions);
    choice.value = draft.check?.roles[candidate.event] || candidate.role;
    controls.set(candidate.event,choice);
    const sample = candidate.first ? "样本 L"+candidate.first+" · "+candidate.count+" 条" : "仅源码中发现的分支";
    const verified = draft.check?.nodes[candidate.event];
    const statuses = {verified:"已验证",observed:"已观测，完整链待证",branch:"已观测分支",conflict:"步骤不符"};
    const check = draft.check ? (verified ? statuses[verified.status]+" · 补充样本 L"+verified.line : "缺少补充日志证据")+" · " : "";
    return row(candidate.label+" · "+candidate.event, check+sample+" · "+candidate.refs.map(r=>r.ref).join("、"),
      field(candidate.event+" 的作用",choice));
  });
  const editor = form("确认并保存标准流程",async () => {
    const roles = selectedRoles();
    const path = Object.values(roles).filter(r=>["start","step","success"].includes(r));
    if (path.length<2 || path[0]!=="start" || path.at(-1)!=="success" || path.slice(1,-1).some(r=>r!=="step"))
      throw Error("正常样本需要一个起点、若干中间步骤和一个完成回调。");
    const result = await api(decide,{decision:"confirm",roles,evidenceRevision:draft.evidenceRevision});
    if (result.issue) throw Error(result.issue);
    await finish("file-diagnosis","已保存标准流程，新报告将自动按此次确认的流程回放。");
  },element("p",draft.name+" · "+draft.platform+" · "+draft.module+" · "+draft.version),
    element("p",(draft.sample.kind==="synthetic"?"合成正常样本":"成员提供的正常样本")+" · "+draft.sample.name+" · "+(draft.model || "源码与日志索引")),
    ...(draft.check ? [element("p",(draft.check.sample.kind==="normal"?"真实正常日志":"合成验收样本")+" · "+draft.check.sample.name+" · "+draft.check.basis+" · "+
      (draft.check.anchors?"完整正常路径已核对":"完整正常路径仍缺证据"))] : []),
    button(draft.check?"更换核对样本":"补充正常日志",()=>supplementFlowDraft(draft,selectedRoles())),...rows);
  const box=element("div");
  box.append(editor,actions(button("稍后核对",()=>dialog.close()),button("丢弃草案",async()=>{
    await api(decide,{decision:"discard",evidenceRevision:draft.evidenceRevision});
    await finish("file-diagnosis","已丢弃草案。");
  })));
  modal("核对 Agent 草案",box);
}

function extractFileScenario(scene) {
  const name = Object.assign(input(64),{value:scene?.name || ""});
  const version = Object.assign(input(128),{value:scene?.sourceVersion || ""});
  const sample = Object.assign(element("input"),{type:"file",accept:".log,.txt",required:true});
  const kind = select("请选择样本来源",[{id:"normal",name:"已核实的正常日志"},{id:"synthetic",name:"合成正常样本"}]);
  const sources = Object.assign(element("input"),{type:"file",multiple:true,required:true,accept:".ts,.ets,.h,.hpp,.cpp,.cc,.c,.kt,.java,.swift,.m,.mm"});
  const moduleField = element("div");
  let moduleChoice, modules;
  const clearModule = () => { moduleChoice=null; moduleField.replaceChildren(); };
  sample.onchange = sources.onchange = clearModule;
  const editor=form("提取候选步骤",async()=>{
    const log = sample.files[0], files=[...sources.files];
    if (!log.size || log.size>16*1024*1024) throw Error("请选取 16 MiB 以内的一段正常日志。");
    if (files.length>6 || files.some(f=>f.size>512*1024) || files.reduce((sum,f)=>sum+f.size,0)>2*1024*1024)
      throw Error("最多选择 6 份参考源码，每份 512 KiB 以内，总计 2 MiB 以内。");
    announce("正在本机比对日志与源码调用点…");
    const chosen = moduleChoice && modules[Number(moduleChoice.value)];
    const result = await api(own("file-scenarios/extract"),{id:scene?.id || crypto.randomUUID(),revision:scene?.revision || 0,
      name:name.value.trim(),version:version.value.trim(),sampleKind:kind.value,sampleName:log.name,sample:(await readSceneFile(log)).data,
      sources:await Promise.all(files.map(readSceneFile)),...chosen});
    if (result.issue) throw Error(result.issue);
    if (result.modules) {
      modules=result.modules;
      moduleChoice=select("请选择业务模块",modules.map((m,i)=>({id:String(i),name:m.platform+" · "+m.module})));
      moduleField.replaceChildren(field("匹配到多个模块",moduleChoice));
      announce("请选择本次要提取的模块，再次提取。");
      return;
    }
    if (!editor.isConnected) return;
    await finish("file-diagnosis","草案已保存，确认后生效。");
    reviewFlowDraft(result);
  },field("场景名称",name),field("正常样本日志",sample),field("样本来源",kind),field("参考源码版本或提交",version),
    field("对应 SDK 源码与错误码文件",sources),moduleField);
  modal("从正常日志与源码提取",editor);
}

function fileSceneManager({scenes,drafts}) {
  const panel = element("details");
  panel.append(element("summary","业务场景管理"), actions(button("从正常日志新建场景",()=>extractFileScenario(null)),
    button("新增业务场景",()=>editFileScenario(null))));
  for(const d of drafts)
    panel.append(row(d.name+" · 待确认",d.sample.name+" · "+d.version,button("核对 Agent 草案",()=>reviewFlowDraft(d))));
  for(const s of scenes) {
    panel.append(row(s.name, s.platform+" · "+s.module+" · "+s.steps.length+" 步 · v"+s.revision+
      (s.enabled?" · 已启用":" · 已停用")+(s.sourceFiles?.length?" · "+s.sourceFiles.length+" 份源码":" · 待绑定源码"),
      button("从正常日志提取",()=>extractFileScenario(s)),button("编辑流程与源码",()=>editFileScenario(s))));
  }
  return panel;
}
