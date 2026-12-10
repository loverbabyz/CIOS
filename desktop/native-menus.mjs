// Translate a live Host generation's registrations into macOS menu items. The socket
// accepts package names only. All executable menu handlers come from the signed bundle.
import {app,Menu} from 'electron';
import {mkdtempSync,readFileSync,rmdirSync} from 'node:fs';
import {createServer} from 'node:net';
import {once} from 'node:events';
import path from 'node:path';
import {pathToFileURL} from 'node:url';

export async function serveNativeMenus(context) {
  const packages=path.join(context.resources,'default-plugins');
  const catalog=JSON.parse(readFileSync(path.join(packages,'native-menus.json'),'utf8'));
  const directory=mkdtempSync('/tmp/cios-menu-'); // Private, short enough for sockaddr_un on macOS.
  const endpoint=path.join(directory,'host');
  const title=app.getName();
  const groupId=title.toLowerCase()+'-tools';
  let owner, installed, previous, closing=false;
  function render(items) {
    if(closing || !app.isReady())return;
    // The upstream desktop owns the application menu. macOS exposes a separate Dock menu.
    const current=app.dock.getMenu();
    if(current!==installed)previous=current;
    if(!items.length) {
      if(installed && current===installed)app.dock.setMenu(previous || Menu.buildFromTemplate([]));
      installed=undefined;
      return;
    }
    const entries=previous?.items || [];
    installed=Menu.buildFromTemplate([...entries,{id:groupId,label:title,submenu:items}]);
    app.dock.setMenu(installed);
  }
  const server=createServer(socket=>{
    let buffer='',sequence=0;
    async function update(line) {
      const ids=JSON.parse(line);
      if(!Array.isArray(ids) || ids.length>64 || ids.some(id=>typeof id!=='string'))throw Error('无效菜单声明');
      const version=++sequence;
      const names=[...new Set(ids)].filter(id=>Object.hasOwn(catalog,id)).sort();
      const groups=await Promise.all(names.map(async id=>{
        const file=path.join(packages,'node_modules',id,catalog[id]);
        return (await import(pathToFileURL(file).href)).items(context);
      }));
      if(owner!==socket || version!==sequence || socket.destroyed)return;
      render(groups.flatMap((group,index)=>index?[{type:'separator'},...group]:group));
    }
    owner?.destroy();
    owner=socket;
    render([]);
    socket.setEncoding('utf8');
    socket.on('error',()=>socket.destroy());
    socket.on('data',chunk=>{
      buffer+=chunk;
      if(buffer.length>8192){socket.destroy();return;}
      const messages=buffer.split('\n');
      buffer=messages.pop();
      for(const line of messages)update(line).catch(error=>{
        console.error('注册签名菜单失败',error.message);socket.destroy();
      });
    });
    socket.once('close',()=>{
      if(owner!==socket)return;
      owner=undefined;render([]);
    });
  });
  server.listen(endpoint);
  await once(server,'listening');
  process.env.CIOS_DESKTOP_MENU_SOCKET=endpoint;
  app.once('will-quit',()=>{
    closing=true;owner?.destroy();
    server.close(()=>{try{rmdirSync(directory);}catch{/* already removed */}});
  });
}
