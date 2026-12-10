// The footer belongs to Harness Settings → Models, outside every workbench webview.
window.__ModuleLoader__.load({id:'cios-platform-models',factory:require=>{
  const React=require('react'),h=React.createElement;
  const {Button,IconChevronDownOutlineRegular}=require('@deepseek-ai/dsh-client-ui-primitives');
  // Use the Models editor's material and sizing. Keep every selector inside this slot.
  const css=`
    .cios-model-defaults {
      display: flex; flex-direction: column; gap: 14px; min-width: 0;
      padding: 14px 16px; border-radius: var(--dsw-radius-lg);
      background: var(--dsw-alias-bg-module-platform); color: var(--dsw-alias-label-primary);
    }
    .cios-model-defaults h3 { margin: 0; font-size: 14px; line-height: 22px; font-weight: 500; }
    .cios-model-defaults p { margin: 0; font-size: 12px; line-height: 18px; overflow-wrap: anywhere; }
    .cios-model-defaults header, .cios-model-defaults label { display: grid; gap: 6px; min-width: 0; }
    .cios-model-defaults header p, .cios-model-defaults .hint { color: var(--dsw-alias-label-tertiary); }
    .cios-model-defaults label { font-size: 12px; line-height: 18px; font-weight: 500; color: var(--dsw-alias-label-secondary); }
    .cios-model-defaults .choice { position: relative; display: flex; min-width: 0; }
    .cios-model-defaults select {
      appearance: none; box-sizing: border-box; width: 100%; min-width: 0; height: 32px;
      padding: 0 32px 0 10px; border: .5px solid var(--dsw-alias-border-l4); border-radius: var(--dsw-radius-md);
      background: var(--dsw-alias-bg-layer-1); color: var(--dsw-alias-label-primary);
      font: inherit; font-size: 14px; line-height: 22px; font-weight: 400; text-overflow: ellipsis;
    }
    .cios-model-defaults select:focus-visible { outline: none; border-color: var(--dsw-alias-state-business-primary); }
    .cios-model-defaults select:disabled { opacity: .6; }
    .cios-model-defaults .chevron {
      position: absolute; inset-inline-end: 12px; top: 50%; transform: translateY(-50%);
      display: flex; pointer-events: none; color: var(--dsw-alias-label-tertiary);
    }
    .cios-model-defaults footer { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 8px; }
    .cios-model-defaults .status:empty { display: none; }
    .cios-model-defaults .status { color: var(--dsw-alias-state-success-primary); }
    .cios-model-defaults .status[data-error="true"] { color: var(--dsw-alias-state-error-primary); }
    @media (forced-colors: active) {
      .cios-model-defaults select:focus-visible { outline: 2px solid Highlight; }
    }
  `;
  function choice(label,value,options,disabled,onChange) {
    return h('label',null,label,h('span',{className:'choice'},
      h('select',{'aria-label':label,value,disabled:disabled || !options?.length,onChange:e=>onChange(e.target.value)},
        options?.map(option=>h('option',{key:option.id,value:option.id},option.name))),
      h('span',{className:'chevron','aria-hidden':true},h(IconChevronDownOutlineRegular,{size:12}))));
  }
  return {inject:['slots','remote','remote.session','remote.settings'],apply(ctx) {
    function Defaults() {
      const [data,setData]=React.useState(null),[provider,setProvider]=React.useState(''),[model,setModel]=React.useState('');
      const [notice,setNotice]=React.useState(null),[saving,setSaving]=React.useState(false);
      const alive=React.useRef(false),generation=React.useRef(0);
      async function refresh() {
        const version=++generation.current;
        try {
          const [catalog,settings]=await Promise.all([ctx.remote.session.modelCatalog(),ctx.remote.settings.describe()]);
          if(!catalog.ok || !settings.ok)throw Error('无法读取基座模型');
          const section=settings.value.namespaces.find(n=>n.ns==='agent-default-model');
          if(!section)throw Error('基座默认模型服务未就绪');
          const groups=catalog.value.groups.filter(g=>g.id!=='cios-local' && g.models.length);
          const current=catalog.value.default;
          const group=groups.find(g=>g.id===current.provider) || groups.find(g=>g.id==='cios-offline') || groups[0];
          if(!alive.current || version!==generation.current)return;
          setData({groups,current,revision:section.revision});
          setProvider(group?.id || '');
          setModel((group?.models.find(m=>group.id===current.provider && m.id===current.model) || group?.models[0])?.id || '');
          return true;
        } catch(e) {if(alive.current && version===generation.current)setNotice({error:true,text:e.message});}
      }
      React.useEffect(()=>{
        alive.current=true;refresh();
        window.addEventListener('cios-platform-catalog-changed',refresh);
        return ()=>{alive.current=false;generation.current++;window.removeEventListener('cios-platform-catalog-changed',refresh);};
      },[]);
      async function save() {
        setSaving(true);
        try {
          const result=await ctx.remote.settings.replace('agent-default-model',{provider,model},data.revision);
          if(!result.ok)throw Error('保存失败，请刷新模型列表后重试。');
          if(await refresh() && alive.current)setNotice({text:'已保存基座默认模型。'});
        } catch(err){if(alive.current)setNotice({error:true,text:err.message});}
        finally {if(alive.current)setSaving(false);}
      }
      const group=data?.groups.find(g=>g.id===provider);
      const selectedGroup=data?.groups.find(g=>g.id===data.current.provider);
      const current=selectedGroup?.models.find(m=>m.id===data.current.model)?.name || data?.current.model;
      return h('section',{'aria-label':'基座默认模型',className:'cios-model-defaults'},
        h('style',null,css),
        h('header',null,h('h3',null,'基座默认模型'),
          data && h('p',null,'当前模型 · '+(selectedGroup?.name || data.current.provider)+' / '+current)),
        choice('默认提供方',provider,data?.groups,saving,id=>{
          const next=data.groups.find(row=>row.id===id);
          setProvider(id);setModel(next.models[0].id);setNotice(null);
        }),
        choice('默认模型',model,group?.models,saving,id=>{setModel(id);setNotice(null);}),
        h('p',{className:'hint'},'新对话使用此模型。可在 Dock 中右键点 CIOS 图标，选择「CIOS → 导入离线模型…」添加 GGUF。协作资料发送前仍需成员授权。'),
        h('footer',null,
          h(Button,{variant:'outline',disabled:saving,onClick:()=>{setNotice(null);refresh();}},'刷新模型列表'),
          h(Button,{variant:'primary',disabled:!model||saving,onClick:save},saving?'正在保存…':'保存基座默认模型')),
        h('p',{className:'status',role:'status','data-error':notice?.error},notice?.text));
    }
    ctx.effect(()=>ctx.slots.inject('settings.models.footer',()=>ctx.slots.register({
      name:'settings.models.footer',id:'cios-platform-default',order:0},Defaults)),'CIOS platform model defaults');
    ctx.effect(()=>{
      const open=event=>{
        const shell=ctx.slots.entries('sidebar.settings').find(row=>row.store);
        if(!shell)return;
        shell.store.create().actions.openSection('models');
        event.preventDefault();
      };
      window.addEventListener('cios-platform-settings',open);
      return ()=>window.removeEventListener('cios-platform-settings',open);
    },'CIOS platform settings menu');
  }};
}});
