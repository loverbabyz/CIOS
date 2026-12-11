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
      data.sources = await Promise.all([...source.files].map(async f=>{
        const reader=new FileReader();
        const data=await new Promise((ok,fail)=>{
          reader.onload=()=>ok(reader.result.split(",")[1]);reader.onerror=()=>fail(Error("读取源码失败"));reader.readAsDataURL(f);
        });
        return {name:f.name,data};
      }));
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

async function fileSceneManager() {
  const {scenes} = await api(own("file-scenarios"));
  const panel = element("details");
  panel.append(element("summary","业务场景管理"), button("新增业务场景",()=>editFileScenario(null)));
  for(const s of scenes) {
    panel.append(row(s.name, s.platform+" · "+s.module+" · "+s.steps.length+" 步 · v"+s.revision+
      (s.enabled?" · 已启用":" · 已停用")+(s.sourceFiles?.length?" · "+s.sourceFiles.length+" 份源码":" · 待绑定源码"),
      button("编辑流程与源码",()=>editFileScenario(s))));
  }
  return panel;
}
