// Browser half of the Cordis plugin, using DSH's main panel and native guest reservation.
window.__ModuleLoader__.load({id:'cios-workbench',factory:require=>{
  const React=require('react');
  const h=React.createElement;
  const names={enterprise:'企业',family:'家庭'};
  const members={enterprise:['复核人','分析员'],family:['成员一','成员二']};
  function Guest({domain,seat,active}) {
    const holder=React.useRef(null);
    const [error,setError]=React.useState('');
    const [attempt,retry]=React.useState(0);
    React.useEffect(()=>{
      let disposed=false, reservation, element;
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
        element.addEventListener('dom-ready',()=>{
          if(!disposed)element.loadURL(url.href).catch(()=>{if(!disposed)setError('无法加载工作台');});
        },{once:true});
        target.append(element);
      }
      setError('');
      mount().catch(err=>{if(!disposed)setError(err.message);});
      return ()=>{disposed=true;if(element)element.remove();if(reservation)bridge.release(reservation.lease).catch(()=>{});};
    },[domain,seat,attempt]);
    return h('div',{style:{display:active?'flex':'none',flex:1,minHeight:0},ref:holder},
      error&&h('div',{role:'alert'},error,' ',h('button',{onClick:()=>retry(x=>x+1)},'重试')));
  }
  function Panel() {
    const [tabs,setTabs]=React.useState([]);
    const [current,setCurrent]=React.useState('');
    React.useEffect(()=>{
      const stop=new AbortController();
      fetch('/cios/domains/status',{signal:stop.signal}).then(r=>r.json()).then(domains=>{
        if(!stop.signal.aborted) select(domains.enterprise?'enterprise':'family',0);
      }).catch(()=>{if(!stop.signal.aborted)select('family',0);});
      return ()=>stop.abort();
    },[]);
    function select(domain,seat){
      setTabs(old=>old.some(t=>t.domain===domain && t.seat===seat)?old:[...old,{domain,seat}]);
      setCurrent(domain+seat);
    }
    return h('section',{'aria-label':'CIOS 协作工作台',style:{height:'100%',width:'100%',display:'flex',flexDirection:'column',minHeight:0}},
      h('nav',{'aria-label':'成员工作台',style:{display:'flex',alignItems:'center',flexWrap:'wrap',gap:8,padding:'8px 14px',borderBottom:'1px solid #87918b55'}},
        ...Object.keys(names).flatMap(domain=>members[domain].map((label,seat)=>
          h('button',{key:domain+seat,'aria-pressed':current===domain+seat,onClick:()=>select(domain,seat),
            style:{cursor:'pointer',padding:'5px 9px',borderRadius:5,fontWeight:current===domain+seat?700:400,
              background:current===domain+seat?'#256a52':'transparent',color:current===domain+seat?'white':'inherit'}},names[domain]+' · '+label)))),
      ...tabs.map(t=>h(Guest,{key:t.domain+t.seat,...t,active:current===t.domain+t.seat})));
  }
  function Icon(){return h('span',{'aria-hidden':true},'◎');}
  return {inject:['slots','layout'],apply(ctx) {
    ctx.effect(()=>ctx.slots.inject('main',()=>ctx.slots.register({name:'main',key:'cios'},Panel)),'CIOS main panel');
    ctx.effect(()=>ctx.slots.inject('sidebar.panellist',()=>ctx.slots.register({
      name:'sidebar.panellist',id:'cios',order:-10,label:()=>'CIOS 工作台'},Icon)),'CIOS navigation');
    // This dedicated profile lands in the workbench. All regular DSH panels stay available.
    ctx.effect(()=>{const timer=setTimeout(()=>ctx.layout.selectPanel('cios'),150);return ()=>clearTimeout(timer);},'CIOS initial panel');
  }};
}});
