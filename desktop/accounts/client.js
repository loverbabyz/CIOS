// A bookmark identifies a login prompt. A fresh DSH partition isolates each switch.
window.__ModuleLoader__.load({id:'cios-accounts',factory:require=>{
  const React=require('react');
  const h=React.createElement;
  const {Button,Input,Modal,SegmentedControl}=require('@deepseek-ai/dsh-client-ui-primitives');
  const names={enterprise:'企业',family:'家庭'};
  const savedKey='cios.account-bookmarks.v1';
  function bookmarks() {
    try {
      const rows=JSON.parse(localStorage.getItem(savedKey) || '[]');
      return rows.filter(row=>row && Object.hasOwn(names,row.domain) && typeof row.id==='string' &&
        /^[0-9a-f-]{36}$/.test(row.id) && typeof row.hint==='string' && row.hint.length<=150);
    } catch {return [];}
  }
  /* CIOS_NATIVE_SURFACE */

  let openSession, featureRegistry, liveAccess;
  const cancelled=()=>new DOMException('账户界面已关闭','AbortError');

  // This fixed function runs inside the isolated account partition.
  async function sendJSON([origin,path,body,post]) {
    if(location.origin!==origin || location.pathname!=='/api/session' ||
       !/^\/api\/[a-z0-9_-]+(?:\/[a-z0-9_-]+)*$/i.test(path))throw Error('无效的域服务请求');
    const options={mode:'same-origin',credentials:'same-origin',cache:'no-store',redirect:'error'};
    if(post) {
      const current=await fetch('/api/session',options);
      if(!current.ok)return {status:current.status};
      const {csrfToken}=await current.json();
      Object.assign(options,{method:'POST',referrerPolicy:'same-origin',
        headers:{'Content-Type':'application/json','X-CSRFToken':csrfToken},body:JSON.stringify(body)});
    }
    const response=await fetch(path,options);
    if(!response.ok)return {status:response.status};
    if(!response.headers.get('Content-Type')?.startsWith('application/json'))throw Error('域服务返回了无效内容');
    const data=await response.json();
    if(data)delete data.csrfToken;
    return {status:response.status,data};
  }
  function requestError(status,path) {
    const text={400:'输入内容无效，请检查后重试。',401:path==='/api/login'?'用户名或密码不正确。':'请重新登录本域账户。',
      403:'当前账户没有此项操作权限。',404:'内容不可用，共享可能已被撤销。',
      409:'状态已变化，请刷新后按最新状态操作。',429:'正在运行的任务较多，请稍后重试。',
      503:'模型或域服务暂不可用，请检查配置后重试。'};
    return Object.assign(Error(text[status] || '操作未完成，请重试。'),{status});
  }

  function connectAccount(host,access) {
    const {domain,partitionKey}=access, bridge=window.dshDesktop?.browser;
    const closed=new AbortController(),pendingWrites=new Set(),chats=new Set();
    let element,lease,origin,locked=false,generation=0;
    const stillCurrent=()=>!closed.signal.aborted && liveAccess?.partitionKey===partitionKey;
    async function open() {
      if(!bridge)throw Error('请从 CIOS 桌面应用打开。');
      const response=await fetch('/cios/domains/'+domain,{cache:'no-store',signal:closed.signal});
      const info=await response.json();
      if(!response.ok)throw Error(info.error || '无法连接本地域服务');
      const url=new URL(info.url);
      if(url.protocol!=='http:' || url.hostname!=='127.0.0.1' || !url.port || url.username || url.password ||
         url.pathname!=='/api/session' || url.search || url.hash)throw Error('无效的域服务地址');
      origin=url.origin;
      if(!stillCurrent())throw cancelled();
      const held=await bridge.acquire('cios:'+domain+':'+partitionKey);
      if(!stillCurrent()){await bridge.release(held.lease);throw cancelled();}
      lease=held.lease;
      element=document.createElement('webview');
      element.dataset.ciosSessionTransport=domain;
      element.hidden=true;
      element.style.display='none';
      element.tabIndex=-1;
      element.setAttribute('aria-hidden','true');
      element.setAttribute('partition',held.partition);
      element.setAttribute('src','about:blank#'+lease);
      await new Promise((resolve,reject)=>{
        const timer=setTimeout(()=>finish(Error('账户服务连接超时。')),30000);
        const abort=()=>finish(cancelled());
        function finish(error) {
          clearTimeout(timer);
          closed.signal.removeEventListener('abort',abort);
          element.removeEventListener('dom-ready',navigate);
          if(error)reject(error);else resolve();
        }
        function navigate() {
          if(element.getURL()===url.href)finish();
          else if(element.getURL().startsWith('about:blank')) {
            if(!stillCurrent())return abort();
            liveAccess.requested=true;
            element.loadURL(url.href).catch(()=>finish(Error('无法连接本地域服务。')));
          } else finish(Error('账户服务地址已改变。'));
        }
        closed.signal.addEventListener('abort',abort,{once:true});
        element.addEventListener('dom-ready',navigate);
        host.append(element);
      });
    }
    const ready=open();
    async function invoke(path,body) {
      await ready;
      if(!stillCurrent() || element.getURL()!==origin+'/api/session')throw cancelled();
      const args=JSON.stringify([origin,path,body??null,body!==undefined]);
      const result=await element.executeJavaScript('('+sendJSON.toString()+')('+args+')');
      if(!stillCurrent())throw cancelled();
      if(result.status<200 || result.status>=300)throw requestError(result.status,path);
      return result.data;
    }
    async function request(path,body) {
      if(locked || !stillCurrent())throw cancelled();
      const before=generation;
      const work=invoke(path,body);
      if(body!==undefined)pendingWrites.add(work);
      try {
        const data=await work;
        if(locked || generation!==before)throw cancelled();
        if(/^\/api\/groups\/[0-9a-f-]{36}\/desktop-chats$/.test(path) && /^[0-9a-f-]{36}$/.test(data.chat))chats.add(data.chat);
        return data;
      } finally {pendingWrites.delete(work);}
    }
    async function lock() {
      locked=true;generation++;chats.clear();
      try {
        // An unused new partition has no credentials. A returning partition reconnects before sign-out.
        if(liveAccess?.requested || pendingWrites.size) {
          await Promise.allSettled([...pendingWrites]);
          if((await invoke('/api/session')).username)await invoke('/api/logout',{});
          if((await invoke('/api/session')).username)throw Error('尚未确认当前账户已退出。');
        }
      } catch(error){locked=false;throw error;}
    }
    async function openChat(id) {
      if(!chats.has(id) || locked || !stillCurrent())throw Error('当前账户没有打开此对话。');
      const deadline=Date.now()+20000;
      while(Date.now()<deadline && stillCurrent() && !locked){
        const state=await fetch('/cios/domains/chats/'+id,{cache:'no-store',signal:closed.signal});
        if(state.ok && (await state.json()).ready) {
          if(!stillCurrent() || locked)throw cancelled();
          return openSession(id);
        }
        await new Promise(resolve=>setTimeout(resolve,200));
      }
      throw Error('无法打开桌面对话，请重试。');
    }
    return {partitionKey,request,lock,openChat,close(){
      locked=true;generation++;chats.clear();closed.abort();
      element?.remove();
      if(lease)bridge.release(lease).catch(()=>{});
    }};
  }

  function Login({domain,hint,onLogin,busy}) {
    return h('form',{id:'login',method:'dialog',onSubmit:async event=>{
      event.preventDefault();
      const form=event.currentTarget,values=new FormData(form);
      const body={username:values.get('username'),password:values.get('password')};
      form.elements.password.value='';
      await onLogin(body);
    },style:{display:'grid',gap:12,margin:'clamp(24px,7vh,72px) auto',padding:20,width:'min(100%,380px)',alignContent:'start'}},
      h('h2',{style:{margin:0}},'登录你的空间'),
      h('p',{style:{margin:0,color:'var(--dsw-alias-label-secondary)'}},names[domain]+'域'),
      h('label',null,'用户名',h(Input,{name:'username',autoComplete:'username',autoCapitalize:'none',spellCheck:false,
        defaultValue:hint || '',maxLength:150,required:true,disabled:busy})),
      h('label',null,'密码',h(Input,{name:'password',type:'password',autoComplete:'current-password',required:true,disabled:busy})),
      h(Button,{type:'submit',variant:'primary',disabled:busy},'登录'));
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
        h('p',null,'当前账户还没有组件调用许可。'));
  }

  function Account({access,controls,onIdentity,onLogout,switching}) {
    const brokerHost=React.useRef(null),surface=React.useRef(null),actions=React.useRef(null);
    actions.current={onIdentity,onLogout};
    const [session,setSession]=React.useState(null),[identity,setIdentity]=React.useState(null);
    const [error,setError]=React.useState(''),[busy,setBusy]=React.useState(false),[attempt,retry]=React.useState(0);
    const [features,setFeatures]=React.useState(()=>featureRegistry.list());
    React.useEffect(()=>{
      const refresh=()=>setFeatures(featureRegistry.list());
      const off=featureRegistry.subscribe(refresh);
      refresh();
      return off;
    },[]);
    React.useLayoutEffect(()=>{
      const transport=connectAccount(brokerHost.current,access);
      controls.current=transport;
      setSession(null);setIdentity(null);setError('');
      transport.request('/api/session').then(data=>{
        if(controls.current!==transport)return;
        setSession({...data,domain:access.domain});
        actions.current.onIdentity(access.partitionKey,data.username);
      }).catch(e=>{if(e.name!=='AbortError' && controls.current===transport)setError(e.message);});
      return ()=>{
        if(controls.current===transport)controls.current=null;
        transport.close();
      };
    },[access.domain,access.partitionKey,attempt]);

    React.useLayoutEffect(()=>{
      if(!session?.username || switching)return;
      const transport=controls.current;
      let alive=true;
      async function request(path,body) {
        if(!alive || typeof path!=='string' || ['/api/login','/api/logout'].includes(path))throw cancelled();
        try {
          const result=await transport.request(path,body);
          if(!alive)throw cancelled();
          return result;
        } catch(err) {
          if(alive && err.status===401) {
            setIdentity(null);setSession({...session,username:''});
            actions.current.onIdentity(access.partitionKey,'');
          }
          throw err;
        }
      }
      const cleanup=mountNativeSurface(surface.current,{domain:access.domain,session,features,request,
        openChat:id=>alive?transport.openChat(id):Promise.reject(cancelled()),
        onLogout:()=>alive && actions.current.onLogout(),
        onIdentity:async()=>{const data=await request('/api/identity');if(alive)setIdentity(data);}
      });
      return ()=>{alive=false;cleanup();};
    },[session,features,access.partitionKey,switching]);
    async function signIn(body) {
      const transport=controls.current;
      if(!transport || busy)return;
      setBusy(true);setError('');
      try {
        await transport.request('/api/login',body);
        const data=await transport.request('/api/session');
        if(controls.current!==transport || !data.username)return;
        setSession({...data,domain:access.domain});
        actions.current.onIdentity(access.partitionKey,data.username);
      } catch(e){if(e.name!=='AbortError' && controls.current===transport)setError(e.message);}
      finally{if(controls.current===transport)setBusy(false);}
    }
    return h('div',{style:{display:'flex',flexDirection:'column',flex:1,minWidth:0,minHeight:0}},
      h('div',{hidden:true,'aria-hidden':true,ref:brokerHost}),
      error && h('div',{role:'alert',style:{padding:12}},error,' ',
        !session && h(Button,{variant:'outline',size:'sm',onClick:()=>retry(x=>x+1)},'重试')),
      !session && !error && h('p',{role:'status',style:{padding:12}},'正在连接'+names[access.domain]+'域…'),
      session && !session.username && h(Login,{domain:access.domain,hint:access.hint,onLogin:signIn,busy}),
      session?.username && h('div',{'data-cios-native-surface':'',ref:surface,style:{display:'flex',flex:1,minHeight:0,minWidth:0}}),
      identity && !switching && h(Identity,{identity,onClose:()=>setIdentity(null)}));
  }

  function Panel() {
    const [saved,setSaved]=React.useState(bookmarks);
    const [access,setAccess]=React.useState(liveAccess || null);
    const [domain,setDomain]=React.useState('enterprise');
    const [username,setUsername]=React.useState('');
    const [busy,setBusy]=React.useState(false);
    const [notice,setNotice]=React.useState('');
    const controls=React.useRef(null),changing=React.useRef(false);
    React.useEffect(()=>{
      const stop=new AbortController();
      fetch('/cios/domains/status',{signal:stop.signal,cache:'no-store'}).then(r=>r.json()).then(status=>{
        if(!stop.signal.aborted && !status.enterprise)setDomain('family');
      }).catch(()=>{});
      return ()=>stop.abort();
    },[]);
    function save(rows) {
      localStorage.setItem(savedKey,JSON.stringify(rows));
      setSaved(rows);
    }
    function activate(next) {
      liveAccess=next;
      setUsername('');
      setAccess(next);
    }
    function authenticated(partitionKey,name) {
      if(changing.current || liveAccess?.partitionKey!==partitionKey)return;
      setUsername(name);
      if(!name)return;
      const rows=bookmarks();
      const known=rows.find(row=>row.domain===access.domain && row.hint===name);
      const entry=known || {id:crypto.randomUUID(),domain:access.domain,hint:name};
      if(!known)save([...rows,entry]);
      const next={...liveAccess,id:entry.id,hint:name};
      liveAccess=next;
      setAccess(next);
    }
    async function change(next,remove=false) {
      if(changing.current)return;
      changing.current=true;
      setBusy(true);setNotice('');
      try {
        if(access) {
          if(!controls.current || controls.current.partitionKey!==access.partitionKey)
            throw Error('请等待当前账户页面就绪后重试。');
          await controls.current.lock();
        }
        if(remove && access)save(bookmarks().filter(row=>row.id!==access.id));
        activate(next?{...next,partitionKey:crypto.randomUUID()}:null);
      } catch(error){setNotice(error.message || '未能确认退出，请重新连接后再切换。');}
      finally{changing.current=false;setBusy(false);}
    }
    const rows=access && !saved.some(row=>row.id===access.id)?[...saved,access]:saved;
    const options=rows.map(row=>({value:row.id,label:names[row.domain]+' · '+(row.hint || '登录')}));
    return h('section',{'aria-label':'CIOS 协作工作台',style:{height:'100%',width:'100%',display:'flex',flexDirection:'column',minHeight:0,minWidth:0}},
      h('nav',{'aria-label':'账户管理',style:{padding:'8px 16px',display:'flex',gap:8,alignItems:'center',flexWrap:'wrap',borderBottom:'1px solid var(--dsw-alias-border-l3)'}},
        options.length>0 && h(SegmentedControl,{id:'cios-account',label:'切换账户',value:access?.id || '',options,
          onChange:value=>{if(value!==access?.id)change(rows.find(row=>row.id===value));}}),
        h('select',{'aria-label':'登录域',value:domain,disabled:busy,onChange:e=>setDomain(e.target.value),
          style:{border:'1px solid var(--dsw-alias-border-l4)',borderRadius:6,padding:'4px 8px',color:'inherit',background:'var(--dsw-alias-bg-layer-1)'}},
          ...Object.entries(names).map(([key,label])=>h('option',{key,value:key},label+'域'))),
        h(Button,{variant:'outline',size:'sm',disabled:busy,onClick:()=>change({id:crypto.randomUUID(),domain,hint:''})},'添加账户'),
        access && h(Button,{variant:'ghost',size:'sm',disabled:busy,onClick:()=>change(null,true)},'移除账户')),
      busy && h('p',{role:'status',style:{paddingInline:16}},'正在确认当前账户已退出…'),
      notice && h('p',{role:'alert',style:{paddingInline:16}},notice),
      access?h('div',{id:'cios-account-'+access.id+'-panel',role:'tabpanel','aria-labelledby':'cios-account-'+access.id,
        'data-account-domain':access.domain,'data-account-username':username,inert:busy || undefined,
        style:{display:'flex',visibility:busy?'hidden':'visible',flex:1,minHeight:0}},
        h(Account,{key:access.partitionKey,access,controls,switching:busy,onIdentity:authenticated,
          onLogout:()=>change({id:access.id,domain:access.domain,hint:access.hint})})):
        h('p',{role:'status',style:{padding:16}},saved.length?'选择已保存的账户以重新登录，或添加其他账户。':'选择登录域，再添加你的账户。'));
  }
  return {inject:['slots','uiWorkspace','ciosNativeFeatures'],apply(ctx) {
    featureRegistry=ctx.ciosNativeFeatures;
    openSession=id=>ctx.uiWorkspace.openSession(id);
    ctx.effect(()=>()=>{liveAccess=null;},'CIOS active account');
    ctx.effect(()=>ctx.slots.inject('cios.accounts',()=>ctx.slots.register({name:'cios.accounts'},Panel)),
      'CIOS account selector');
  }};
}});
