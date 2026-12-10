// Cordis owns both the service and its connection. Closing the generation removes its Mac menu.
const {createConnection}=require('node:net');
exports.name='cios-desktop-shell';
exports.apply=function(ctx) {
  const endpoint=process.env.CIOS_DESKTOP_MENU_SOCKET;
  if(!endpoint)return;
  const active=new Set();
  const socket=createConnection(endpoint);
  const publish=()=>{
    if(!socket.connecting && !socket.destroyed)socket.write(JSON.stringify([...active])+'\n');
  };
  socket.once('connect',publish);
  socket.on('error',error=>ctx.logger.warn('原生菜单连接已关闭：'+error.code));
  ctx.effect(()=>()=>socket.destroy(),'native menu connection');
  ctx.provide('ciosDesktopMenu',{
    register(name) {
      active.add(name);publish();
      return ()=>{active.delete(name);publish();};
    }
  });
};
