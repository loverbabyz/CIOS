// The login plugin has already authenticated this entire desktop.
window.__ModuleLoader__.load({id:'cios-accounts',factory:require=>{
  const React=require('react'),h=React.createElement;
  const {Button,Modal}=require('@deepseek-ai/dsh-client-ui-primitives');
  const names={enterprise:'企业',family:'家庭'};
  /* CIOS_NATIVE_SURFACE */
  let registry,openSession;
  const headers={'X-CIOS-Desktop':'1','Content-Type':'application/json'};
  async function switchAccount() {
    const reply=await fetch('/api/cios-member',{method:'POST',headers,body:JSON.stringify({route:'switch'})});
    if(!reply.ok)throw Error('未能切换桌面账户。');
  }
  async function api(route,body) {
    const response=await fetch('/api/cios-member',{method:'POST',headers,body:JSON.stringify({route,body}),cache:'no-store'});
    if(response.status===401){await switchAccount();throw Error('会话已过期，请重新登录。');}
    const errors={400:'输入内容无效，请检查后重试。',403:'当前账户没有此项操作权限。',404:'内容不可用，共享可能已撤销。',
      409:'状态已变化，请刷新后按最新状态操作。',429:'正在运行的任务较多，请稍后重试。',503:'模型或域服务暂不可用，请检查配置后重试。'};
    if(!response.ok)throw Object.assign(Error(errors[response.status] || '未完成操作，请重试。'),{status:response.status});
    return response.json();
  }
  function Identity({identity,onClose}) {
    const rights={'space.create':'创建协作空间','private.read':'读取本人资料','private.write':'保存本人资料',
      'members.read':'查看空间成员','members.invite':'邀请空间成员','roles.assign':'分配空间角色',
      'missions.create':'发起协作目标','agents.read':'查看 Agent 插件','agents.manage':'管理 Agent 插件'};
    const roles={owner:'空间创建者','agent-manager':'Agent 管理员',member:'空间成员'};
    const permissions=list=>list.map(key=>rights[key] || key).join('、');
    return h(Modal,{open:true,title:'身份与权限',closeLabel:'关闭',onClose},
      h('h3',null,identity.username+' · '+names[identity.domain]+'域'),
      h('p',null,identity.roles.map(role=>role.label).join('、')),
      h('h3',null,'账户权限'),h('p',null,permissions(identity.permissions)),
      h('h3',null,'协作空间'),identity.spaces.length?identity.spaces.map(space=>h('section',{key:space.id},
        h('strong',null,space.name+' · '+(roles[space.role] || space.role)),h('p',null,permissions(space.permissions)))):
        h('p',null,'尚未加入协作空间。'),
      h('h3',null,'可调用组件'),identity.tools.length?identity.tools.map(tool=>h('p',{key:tool.name+'@'+tool.version},tool.name+' · '+tool.version)):
        h('p',null,'当前账户还没有组件调用许可。'),
      h(Button,{variant:'ghost',onClick:switchAccount},'退出登录'));
  }


  function Panel() {
    const host=React.useRef(null);
    const [session,setSession]=React.useState(null),[identity,setIdentity]=React.useState(null);
    const [error,setError]=React.useState(''),[features,setFeatures]=React.useState(()=>registry.list());
    React.useEffect(()=>{
      let live=true;
      api('/api/session').then(data=>{if(live)setSession(data);}).catch(e=>{if(live)setError(e.message);});
      const off=registry.subscribe(()=>setFeatures(registry.list()));
      return ()=>{live=false;off();};
    },[]);
    React.useLayoutEffect(()=>{
      if(!session)return;
      let live=true;
      const chats=new Set();
      async function request(route,body) {
        const result=await api(route,body);
        if(!live)throw new DOMException('界面已关闭','AbortError');
        if(route.endsWith('/desktop-chats') && result.chat)chats.add(result.chat);
        return result;
      }
      async function openChat(id) {
        if(!chats.has(id))throw Error('请从本账号的协作目标打开对话。');
        const limit=Date.now()+20000;
        while(live && Date.now()<limit) {
          const r=await fetch('/cios/domains/chats/'+id,{cache:'no-store'});
          if(r.ok && (await r.json()).ready && live)return openSession(id);
          await new Promise(resolve=>setTimeout(resolve,200));
        }
        throw Error('无法打开桌面对话，请重试。');
      }
      const cleanup=mountNativeSurface(host.current,{domain:session.domain,session,features,request,openChat,
        onLogout:switchAccount,onIdentity:async()=>{const data=await request('/api/identity');if(live)setIdentity(data);}});
      return ()=>{live=false;cleanup();};
    },[session,features]);
    return h('section',{'aria-label':'CIOS 协作工作台',role:'tabpanel','data-account-domain':session?.domain,
      'data-account-username':session?.username,style:{height:'100%',width:'100%',display:'flex',flexDirection:'column',minHeight:0}},
      session?h('div',{ref:host,'data-cios-native-surface':'',style:{display:'flex',flex:1,minWidth:0,minHeight:0}}):
        h('p',{role:error?'alert':'status'},error || '正在连接你的空间…'),
      identity && h(Identity,{identity,onClose:()=>setIdentity(null)}));
  }
  return {inject:['slots','uiWorkspace','ciosNativeFeatures'],apply(ctx) {
    registry=ctx.ciosNativeFeatures;
    openSession=id=>ctx.uiWorkspace.openSession(id);
    ctx.effect(()=>ctx.slots.inject('cios.accounts',()=>ctx.slots.register({name:'cios.accounts'},Panel)),'CIOS member desktop');
    ctx.effect(()=>ctx.slots.inject('conversation.input.left',()=>ctx.slots.register({name:'conversation.input.left',
      id:'cios-account-switch',order:11},()=>h(Button,{variant:'ghost',size:'sm',onClick:switchAccount},'切换账号'))),'CIOS conversation identity');
  }};
}});
