// Compose active DSH features. Domain data and sessions belong to the API service.
const {createViews} = require('./views.cjs');
const {openGateway} = require('./gateway.cjs');
exports.name = 'cios-workbench';
exports.inject = ['webServer','ciosDomains'];
exports.apply = function apply(ctx) {
  const views = createViews();
  ctx.provide('ciosAppViews',views);
  ctx.inject(['ciosDesktopMenu'],scope=>scope.effect(()=>scope.ciosDesktopMenu.register(exports.name),'workbench menu'));
  const gateways = new Map();
  let disposed = false;
  function gateway(domain) {
    if (!gateways.has(domain)) {
      const ready = openGateway(domain,ctx.ciosDomains,views).catch(error=>{
        gateways.delete(domain);
        throw error;
      });
      gateways.set(domain,ready);
    }
    return gateways.get(domain);
  }
  ctx.effect(()=>()=>{ disposed=true; for (const ready of gateways.values()) ready.then(server=>server.close(),()=>{}); },
    'CIOS application views');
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
      await ctx.ciosDomains.port(name);
      if (disposed) return new Response(null,{status:503});
      return Response.json({domain:name,url:(await gateway(name)).url},{headers});
    } catch (error) { return Response.json({error:error.message},{status:503,headers}); }
  }}),'CIOS application entry');
};
