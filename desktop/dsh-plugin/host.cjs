exports.name = 'cios-workbench';
exports.inject = ['webServer','ciosDomains'];
exports.apply = function apply(ctx) {
  let disposed = false;
  ctx.effect(() => () => { disposed = true; });
  ctx.inject(['ciosDesktopMenu'],scope=>scope.effect(()=>scope.ciosDesktopMenu.register(exports.name),'workbench menu'));
  ctx.effect(()=>ctx.webServer.register({kind:'prefix',path:'/cios/domains',resource:async req=>{
    const url=new URL(req.url);
    const headers={'Cache-Control':'no-store'};
    if (req.method!=='GET' || url.search || disposed) return new Response(null,{status:404});
    const chat=url.pathname.match(/^\/cios\/domains\/chats\/([0-9a-f-]{36})$/);
    if (chat) return Response.json({ready:ctx.ciosDomains.chatReady(chat[1])},{headers});
    try {
      if (url.pathname==='/cios/domains/status') return Response.json(await ctx.ciosDomains.status(),{headers});
      const name=url.pathname.match(/^\/cios\/domains\/(family|enterprise)$/)?.[1];
      if (!name) return new Response(null,{status:404});
      const port=await ctx.ciosDomains.port(name);
      if (disposed) return new Response(null,{status:503});
      return Response.json({domain:name,url:`http://127.0.0.1:${port}/api/session`},{headers});
    } catch (error) { return Response.json({error:error.message},{status:503,headers}); }
  }}),'CIOS application entry');
};
