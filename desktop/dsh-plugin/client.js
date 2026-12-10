// The DSH renderer owns the workbench. Its active plugins contribute account and business controls.
window.__ModuleLoader__.load({id:'cios-workbench',factory:require=>{
  const h=require('react').createElement;
  const {Button,IconWorkspaceTreeOutlineRegular}=require('@deepseek-ai/dsh-client-ui-primitives');
  function Panel({renderSlot}) {
    return renderSlot('cios.accounts',{},{
      fallback:h('p',{role:'status',style:{padding:16}},'请在插件管理中启用「CIOS 多用户账户」以登录你的账户。')
    });
  }
  function Icon(){return h(IconWorkspaceTreeOutlineRegular,{size:18,'aria-hidden':true});}
  return {inject:['slots','layout'],apply(ctx) {
    const features = new Map(), listeners = new Set();
    const notify = () => { for (const listener of listeners) listener(); };
    ctx.provide('ciosNativeFeatures', {
      register(feature) {
        if (!feature || typeof feature.id !== 'string' || !Number.isInteger(feature.order) || features.has(feature.id))
          throw Error('无效或重复的 CIOS 原生界面插件');
        features.set(feature.id,feature);
        notify();
        return () => {
          if (features.get(feature.id) === feature) { features.delete(feature.id); notify(); }
        };
      },
      list: () => [...features.values()].sort((a,b)=>a.order-b.order || a.id.localeCompare(b.id)),
      subscribe(listener) { listeners.add(listener); return () => listeners.delete(listener); }
    });
    ctx.effect(()=>ctx.slots.inject('conversation.input.left',()=>ctx.slots.register({
      name:'conversation.input.left',id:'cios-back',order:10},
      ()=>h(Button,{variant:'ghost',size:'sm',icon:h(Icon),onClick:()=>ctx.layout.selectPanel('cios')},'CIOS 工作台'))),'CIOS conversation navigation');
    let opened=false;
    ctx.effect(()=>ctx.slots.inject('main',()=>{
      const release=ctx.slots.register({name:'main',key:'cios',children:{'cios.accounts':{kind:'single',scope:'root'}}},Panel);
      if(!opened) { ctx.layout.selectPanel('cios'); opened=true; }
      return release;
    }),'CIOS main panel');
    ctx.effect(()=>ctx.slots.inject('sidebar.panellist',()=>ctx.slots.register({
      name:'sidebar.panellist',id:'cios',order:-10,label:()=>'CIOS 工作台'},Icon)),'CIOS navigation');
  }};
}});
