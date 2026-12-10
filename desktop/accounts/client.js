// A bookmark identifies a login prompt. A fresh DSH partition isolates each switch.
window.__ModuleLoader__.load({id:'cios-accounts',factory:require=>{
  const React=require('react');
  const h=React.createElement;
  const {Button,SegmentedControl}=require('@deepseek-ai/dsh-client-ui-primitives');
  const names={enterprise:'企业',family:'家庭'};
  const savedKey='cios.account-bookmarks.v1';
  function bookmarks() {
    try {
      const rows=JSON.parse(localStorage.getItem(savedKey) || '[]');
      return rows.filter(row=>row && Object.hasOwn(names,row.domain) && typeof row.id==='string' &&
        /^[0-9a-f-]{36}$/.test(row.id) && typeof row.hint==='string' && row.hint.length<=150);
    } catch {return [];}
  }
  // Guest documents have their own cascade. Only transfer presentation values to our local pages.
  const colors=['bg-base','bg-layer-1','bg-module-platform','label-primary','label-secondary',
    'label-primary-foreground','button-primary-fill','button-primary-hover','border-l3','border-l4',
    'interactive-bg-hover','interactive-bg-active','state-business-primary'];
  function guestTheme() {
    const source=getComputedStyle(document.body),style=document.createElement('span').style;
    style.colorScheme=document.body.hasAttribute('data-ds-dark-theme')?'dark':'light';
    style.fontFamily=source.fontFamily;
    for(const name of colors) {
      const token='--dsw-alias-'+name,value=source.getPropertyValue(token).trim();
      if(CSS.supports('color',value))style.setProperty(token,value);
    }
    return ':root.cios-workbench {'+style.cssText+'}';
  }
  let openSession, liveAccess;
  // Runs inside the selected account partition. Cookies and CSRF tokens stay in the guest.
  async function guestSession(origin, lock) {
    if(location.origin!==origin || !['/app/','/family/'].includes(location.pathname)) throw Error('账户页面尚未就绪');
    const options={mode:'same-origin',credentials:'same-origin',cache:'no-store'};
    async function read() {
      const response=await fetch('/api/session',options);
      if(!response.ok)throw Error('无法核对当前账户');
      return response.json();
    }
    const resume=lock && window.ciosPrepareAccountSwitch ? await window.ciosPrepareAccountSwitch() : null;
    try {
      let state=await read();
      if(lock && state.username) {
        const response=await fetch('/api/logout',{...options,method:'POST',referrerPolicy:'same-origin',
          headers:{'Content-Type':'application/json','X-CSRFToken':state.csrfToken},body:'{}'});
        if(!response.ok)throw Error('当前账户退出失败');
        state=await read();
        if(state.username)throw Error('尚未确认当前账户已退出');
      }
      return state.username || '';
    } finally {resume?.();}
  }

  function Guest({access,controls,onIdentity}) {
    const {domain,partitionKey}=access;
    const identity=React.useRef(onIdentity);
    identity.current=onIdentity;
    const holder=React.useRef(null);
    const [error,setError]=React.useState('');
    const [attempt,retry]=React.useState(0);
    React.useLayoutEffect(()=>{
      let disposed=false, reservation, element, observer;
      const bridge=window.dshDesktop?.browser;
      const target=holder.current;
      // A new partition that never connected cannot hold an authenticated session.
      let requested=Boolean(liveAccess?.requested), inspectSession, settle;
      const ready=new Promise(resolve=>{settle=resolve;});
      function fail(message) {
        settle();
        if(!disposed)setError(message);
      }
      controls.current={partitionKey,lock:async()=>{
        if(!requested)return;
        // A returning panel may take a moment to reattach the existing partition.
        // Wait for its first authenticated read before asking that partition to log out.
        let timer;
        try {
          if(!inspectSession)await Promise.race([ready,new Promise(resolve=>{timer=setTimeout(resolve,30000);})]);
          if(disposed || !inspectSession)throw Error('无法核对当前账户，请恢复连接后重试。');
          await inspectSession(true);
        } finally {clearTimeout(timer);}
      }};
      async function mount() {
        if(!bridge)throw Error('请从 CIOS 桌面应用打开。');
        const response=await fetch('/cios/domains/'+domain,{cache:'no-store'});
        const info=await response.json();
        if(!response.ok)throw Error(info.error || '无法连接本机工作台');
        const url=new URL(info.url);
        if(url.protocol!=='http:'||url.hostname!=='127.0.0.1'||!url.port||url.username||url.password||url.pathname!=='/app/')throw Error('无效工作台地址');
        if(disposed)return;
        const held=await bridge.acquire('cios:'+domain+':'+partitionKey);
        if(disposed){await bridge.release(held.lease);return;}
        reservation=held;
        element=document.createElement('webview');
        element.setAttribute('partition',held.partition);
        element.setAttribute('src','about:blank#'+held.lease);
        element.style.cssText='display:flex;width:100%;height:100%;flex:1';
        let sheet, revision=0;
        async function applyTheme() {
          const version=++revision, destination=new URL(element.getURL());
          if(destination.origin!==url.origin || !['/app/','/family/'].includes(destination.pathname))return;
          const next=await element.insertCSS(guestTheme());
          if(disposed)return;
          if(version!==revision){await element.removeInsertedCSS(next);return;}
          const previous=sheet;
          sheet=next;
          if(previous)await element.removeInsertedCSS(previous);
        }
        // A guest can navigate or be released while Electron is applying the stylesheet.
        const syncTheme=()=>applyTheme().catch(()=>{});
        observer=new MutationObserver(syncTheme);
        observer.observe(document.body,{attributes:true,attributeFilter:['style','class','data-ds-dark-theme']});
        const inspect=lock=>element.executeJavaScript('('+guestSession.toString()+')('+JSON.stringify(url.origin)+','+lock+')');
        element.addEventListener('dom-ready',async ()=>{
          if(disposed || !element.getURL().startsWith(url.origin+'/'))return;
          sheet=undefined;
          syncTheme();
          try {
            const username=await inspect(false);
            if(disposed)return;
            inspectSession=inspect;
            settle();
            identity.current(partitionKey,username);
          } catch {fail('无法核对登录状态，请重试。');}
        });
        element.addEventListener('did-navigate-in-page',async event=>{
          if(disposed || !event.isMainFrame)return;
          const next=new URL(event.url);
          const match=next.hash.match(/^#chat\/([a-f0-9-]{36})$/);
          if(next.origin!==url.origin || next.pathname!==url.pathname || !match)return;
          try {
            const limit=Date.now()+20000;
            while(!disposed && Date.now()<limit) {
              const state=await fetch('/cios/domains/chats/'+match[1],{cache:'no-store'});
              if(state.ok && (await state.json()).ready) {
                if(!disposed)openSession(match[1]);
                return;
              }
              await new Promise(resolve=>setTimeout(resolve,200));
            }
            if(!disposed)setError('原生对话未能打开，请重试。');
          } catch {if(!disposed)setError('无法打开桌面对话，请重试。');}
        });
        element.addEventListener('dom-ready',()=>{
          if(disposed)return;
          requested=true;
          if(liveAccess?.partitionKey===partitionKey)liveAccess={...liveAccess,requested:true};
          element.loadURL(url.href).catch(()=>fail('无法加载工作台'));
        },{once:true});
        target.append(element);
      }
      setError('');
      mount().catch(err=>fail(err.message));
      return ()=>{disposed=true;settle();observer?.disconnect();
        if(controls.current?.partitionKey===partitionKey)controls.current=null;
        if(element)element.remove();if(reservation)bridge.release(reservation.lease).catch(()=>{});};
    },[domain,partitionKey,attempt]);
    return h('div',{style:{display:'flex',flex:1,minHeight:0},ref:holder},
      error&&h('div',{role:'alert',style:{padding:16}},error,' ',h(Button,{variant:'outline',size:'sm',onClick:()=>retry(x=>x+1)},'重试')));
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
        h(Guest,{key:access.partitionKey,access,controls,onIdentity:authenticated})):
        h('p',{role:'status',style:{padding:16}},saved.length?'选择已保存的账户以重新登录，或添加其他账户。':'选择登录域，再添加你的账户。'));
  }
  return {inject:['slots','uiWorkspace'],apply(ctx) {
    openSession=id=>ctx.uiWorkspace.openSession(id);
    ctx.effect(()=>()=>{liveAccess=null;},'CIOS active account');
    ctx.effect(()=>ctx.slots.inject('cios.accounts',()=>ctx.slots.register({name:'cios.accounts'},Panel)),
      'CIOS account selector');
  }};
}});
