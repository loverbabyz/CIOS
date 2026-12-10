const net = require('node:net');
exports.name='cios-accounts';
exports.inject=['connection','ciosDomains'];

function fromMain(action) {
  return new Promise((resolve,reject)=>{
    const socket=net.createConnection(process.env.CIOS_ACCOUNT_SOCKET);
    let reply='';
    socket.setEncoding('utf8');socket.setTimeout(5000,()=>socket.destroy(Error('账户服务超时')));
    socket.once('connect',()=>socket.write(process.env.CIOS_ACCOUNT_NONCE+' '+action+'\n'));
    socket.on('data',part=>{reply+=part;if(reply.length>4096)socket.destroy(Error('无效响应'));});
    socket.once('error',reject);
    socket.once('end',()=>{try{resolve(JSON.parse(reply));}catch(error){reject(error);}});
  });
}
exports.apply=function(ctx) {
  ctx.inject(['ciosDesktopMenu'],scope=>scope.effect(()=>scope.ciosDesktopMenu.register(exports.name),'CIOS account menu'));
  const headers={'Cache-Control':'private, no-store'};
  ctx.effect(()=>ctx.connection.fetch.register({path:'/api/cios-member',methods:['POST'],requestBody:'buffered',fetch:async req=>{
    if(req.headers.get('Content-Type')?.split(';')[0]!=='application/json')return new Response(null,{status:415,headers});
    try {
      const {route,body}=await req.json();
      if(route==='switch')return Response.json(await fromMain('switch'),{headers});
      if(typeof route!=='string' || !/^\/api(?:\/[a-zA-Z0-9_-]+)+$/.test(route) || ['/api/login','/api/logout'].includes(route))
        return new Response(null,{status:404,headers});
      const member=await fromMain('session');
      const port=await ctx.ciosDomains.port(member.domain);
      const origin='http://127.0.0.1:'+port;
      const prefix=member.domain==='enterprise'?'cios_enterprise_':'cios_';
      const options={method:body===undefined?'GET':'POST',redirect:'error',headers:{Cookie:prefix+'session='+member.key}};
      if(body!==undefined) {
        const seed=await fetch(origin+'/api/session',{headers:options.headers,redirect:'error'});
        const token=await seed.json();
        if(token.username!==member.username)return new Response(null,{status:401,headers});
        const csrf=seed.headers.getSetCookie().map(v=>v.split(';')[0]).find(v=>v.startsWith(prefix+'csrf='));
        if(!csrf)throw Error('CSRF 会话不可用');
        options.headers={Cookie:options.headers.Cookie+'; '+csrf,Origin:origin,'X-CSRFToken':token.csrfToken,'Content-Type':'application/json'};
        options.body=JSON.stringify(body);
      }
      const response=await fetch(origin+route,options);
      const data=await response.json();
      if(route==='/api/session' && data.username!==member.username) return new Response(null,{status:401,headers});
      delete data.csrfToken;
      if(route==='/api/session')data.domain=member.domain;
      return Response.json(data,{status:response.status,headers});
    } catch {return Response.json({error:'desktop_unavailable'},{status:503,headers});}
  }}),'authenticated desktop API');
};
