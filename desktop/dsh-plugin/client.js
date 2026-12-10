// The workbench composes contributions. Member seats are installed by the account plugin.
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
