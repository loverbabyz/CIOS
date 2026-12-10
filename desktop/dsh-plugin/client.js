// Browser half of the Cordis plugin, using DSH's main panel and native guest reservation.
window.__ModuleLoader__.load({id:'cios-workbench',factory:require=>{
  const React=require('react');
  const h=React.createElement;
  const {Button,SegmentedControl,IconWorkspaceTreeOutlineRegular}=require('@deepseek-ai/dsh-client-ui-primitives');
  const names={enterprise:'企业',family:'家庭'};
  const members={enterprise:['复核人','分析员'],family:['成员一','成员二']};
  const seats=Object.keys(names).flatMap(domain=>members[domain].map((label,seat)=>({
    domain,seat,value:domain+seat,label:names[domain]+' · '+label
  })));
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
  let openSession, lastSeat;
  function Guest({domain,seat}) {
    const holder=React.useRef(null);
    const [error,setError]=React.useState('');
    const [attempt,retry]=React.useState(0);
    React.useEffect(()=>{
      let disposed=false, reservation, element, observer;
      const bridge=window.dshDesktop?.browser;
      const target=holder.current;
      async function mount() {
        if(!bridge)throw Error('请从 CIOS 桌面应用打开。');
        const response=await fetch('/cios/domains/'+domain,{cache:'no-store'});
        const info=await response.json();
        if(!response.ok)throw Error(info.error || '无法连接本机工作台');
        const url=new URL(info.url);
        if(url.protocol!=='http:'||url.hostname!=='127.0.0.1'||!url.port||url.pathname!=='/workbench/')throw Error('无效工作台地址');
        if(disposed)return;
        const held=await bridge.acquire('cios:'+domain+':'+seat);
        if(disposed){await bridge.release(held.lease);return;}
        reservation=held;
        element=document.createElement('webview');
        element.setAttribute('partition',held.partition);
        element.setAttribute('src','about:blank#'+held.lease);
        element.style.cssText='display:flex;width:100%;height:100%;flex:1';
        let sheet, revision=0;
        async function applyTheme() {
          const version=++revision, destination=new URL(element.getURL());
          if(destination.origin!==url.origin || !['/workbench/','/'].includes(destination.pathname))return;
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
        element.addEventListener('dom-ready',()=>{sheet=undefined;syncTheme();});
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
          if(!disposed)element.loadURL(url.href).catch(()=>{if(!disposed)setError('无法加载工作台');});
        },{once:true});
        target.append(element);
      }
      setError('');
      mount().catch(err=>{if(!disposed)setError(err.message);});
      return ()=>{disposed=true;observer?.disconnect();
        if(element)element.remove();if(reservation)bridge.release(reservation.lease).catch(()=>{});};
    },[domain,seat,attempt]);
    return h('div',{style:{display:'flex',flex:1,minHeight:0},ref:holder},
      error&&h('div',{role:'alert',style:{padding:16}},error,' ',h(Button,{variant:'outline',size:'sm',onClick:()=>retry(x=>x+1)},'重试')));
  }
  function Panel() {
    const [tabs,setTabs]=React.useState([]);
    const [current,setCurrent]=React.useState('');
    React.useEffect(()=>{
      const stop=new AbortController();
      fetch('/cios/domains/status',{signal:stop.signal}).then(r=>r.json()).then(domains=>{
        if(!stop.signal.aborted) select(...(lastSeat || [domains.enterprise?'enterprise':'family',0]));
      }).catch(()=>{if(!stop.signal.aborted)select('family',0);});
      return ()=>stop.abort();
    },[]);
    function select(domain,seat){
      lastSeat=[domain,seat];
      setTabs(old=>old.some(t=>t.domain===domain && t.seat===seat)?old:[...old,{domain,seat}]);
      setCurrent(domain+seat);
    }
    return h('section',{'aria-label':'CIOS 协作工作台',style:{height:'100%',width:'100%',display:'flex',flexDirection:'column',minHeight:0,minWidth:0}},
      h('nav',{'aria-label':'成员工作台',style:{padding:'8px 16px',overflowX:'auto',flexShrink:0,borderBottom:'1px solid var(--dsw-alias-border-l3)'}},
        current && h(SegmentedControl,{id:'cios-seat',label:'切换成员席位',value:current,options:seats,onChange:value=>{
          const next=seats.find(s=>s.value===value);
          select(next.domain,next.seat);
        }})),
      ...seats.map(s=>h('div',{key:s.value,id:'cios-seat-'+s.value+'-panel',role:'tabpanel','aria-labelledby':'cios-seat-'+s.value,
        style:{display:current===s.value?'flex':'none',flex:1,minHeight:0}},
        tabs.some(t=>t.domain===s.domain && t.seat===s.seat) && h(Guest,{domain:s.domain,seat:s.seat}))));
  }
  function Icon(){return h(IconWorkspaceTreeOutlineRegular,{size:18,'aria-hidden':true});}
  return {inject:['slots','layout','uiWorkspace'],apply(ctx) {
    openSession=id=>ctx.uiWorkspace.openSession(id);
    ctx.effect(()=>ctx.slots.inject('conversation.input.left',()=>ctx.slots.register({
      name:'conversation.input.left',id:'cios-back',order:10},
      ()=>h(Button,{variant:'ghost',size:'sm',icon:h(Icon),onClick:()=>ctx.layout.selectPanel('cios')},'CIOS 工作台'))),'CIOS conversation navigation');
    let opened=false;
    ctx.effect(()=>ctx.slots.inject('main',()=>{
      const release=ctx.slots.register({name:'main',key:'cios'},Panel);
      if(!opened) { ctx.layout.selectPanel('cios'); opened=true; }
      return release;
    }),'CIOS main panel');
    ctx.effect(()=>ctx.slots.inject('sidebar.panellist',()=>ctx.slots.register({
      name:'sidebar.panellist',id:'cios',order:-10,label:()=>'CIOS 工作台'},Icon)),'CIOS navigation');
  }};
}});
