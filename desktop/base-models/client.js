// The footer belongs to Harness Settings → Models, outside every workbench webview.
window.__ModuleLoader__.load({id:'cios-platform-models',factory:require=>{
  const React=require('react'),h=React.createElement;
  return {inject:['slots','remote','remote.session','remote.settings'],apply(ctx) {
    function Defaults() {
      const [data,setData]=React.useState(null),[provider,setProvider]=React.useState(''),[model,setModel]=React.useState('');
      const [notice,setNotice]=React.useState(''),[saving,setSaving]=React.useState(false);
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
        } catch(e) {if(alive.current && version===generation.current)setNotice(e.message);}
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
          await refresh();
          if(alive.current)setNotice('已保存基座默认模型。');
        } catch(err){if(alive.current)setNotice(err.message);}
        finally {if(alive.current)setSaving(false);}
      }
      const group=data?.groups.find(g=>g.id===provider);
      const selectedGroup=data?.groups.find(g=>g.id===data.current.provider);
      const current=selectedGroup?.models.find(m=>m.id===data.current.model)?.name || data?.current.model;
      return h('section',{'aria-label':'基座默认模型',style:{margin:'18px 0',display:'grid',gap:8,maxWidth:620}},
        h('h3',{style:{margin:0}},'基座默认模型'), data && h('div',null,'当前模型 · '+(selectedGroup?.name || data.current.provider)+' / '+current),
        h('label',null,'默认提供方 ',h('select',{'aria-label':'默认提供方',value:provider,disabled:saving,onChange:e=>{
          const next=data.groups.find(g=>g.id===e.target.value);setProvider(next.id);setModel(next.models[0].id);setNotice('');
        }},data?.groups.map(g=>h('option',{key:g.id,value:g.id},g.name)))),
        h('label',null,'默认模型 ',h('select',{'aria-label':'默认模型',value:model,disabled:saving,onChange:e=>{setModel(e.target.value);setNotice('');}},
          group?.models.map(m=>h('option',{key:m.id,value:m.id},m.name)))),
        h('div',null,h('button',{type:'button',disabled:!model||saving,onClick:save},'保存基座默认模型'),' ',
          h('button',{type:'button',disabled:saving,onClick:()=>{setNotice('');refresh();}},'刷新模型列表')),
        h('small',null,'在 Dock 中右键点 CIOS 图标，通过「CIOS → 导入离线模型…」添加 GGUF。新对话使用基座默认模型，协作向外部提供方发送资料前仍需授权。'),
        h('div',{role:'status'},notice));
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
