const {readFileSync,realpathSync} = require("node:fs");
const path = require("node:path");
const {EventEmitter} = require("node:events");

// A Cordis effect owns each contribution, including its public assets.
function createViews() {
  const plugins = new Map(), changes = new EventEmitter();
  let revision = 0;
  function changed() { changes.emit("change", ++revision); }
  return {
    register(directory, descriptor) {
      const {id, order, workbench = [], family = []} = descriptor;
      if (!/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(id) || !Number.isInteger(order) || plugins.has(id))
        throw Error("无效或重复的 CIOS 界面插件");
      const root = realpathSync(directory);
      const assets = new Map();
      for (const name of [...workbench, ...family]) {
        if (!/^assets\/[a-z0-9-]+\.js$/.test(name)) throw Error("无效的插件脚本路径");
        const file = realpathSync(path.join(root, name));
        if (!file.startsWith(root + path.sep)) throw Error("资源超出插件目录");
        assets.set("/plugins/" + id + "/" + name, readFileSync(file));
      }
      plugins.set(id, {id, order, workbench, family, assets});
      changed();
      return () => { if (plugins.delete(id)) changed(); };
    },
    has: id => plugins.has(id),
    config(domain, view) {
      const entries = [...plugins.values()].sort((a,b)=>a.order-b.order || a.id.localeCompare(b.id));
      return {domain, view, revision, features: entries.map(p=>p.id),
        scripts: entries.flatMap(p=>p[view].map(name=>"/plugins/"+p.id+"/"+name))};
    },
    asset(url) { return plugins.get(url.split("/")[2])?.assets.get(url); },
    onChange(listener) {
      changes.on("change", listener);
      listener(revision);
      return () => changes.off("change", listener);
    }
  };
}
module.exports = {createViews};
