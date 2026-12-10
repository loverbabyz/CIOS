// A bare CIOS base can save and run a GGUF before any business domain exists.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const {execFileSync}=require('node:child_process');
const {_electron}=require('playwright-core');
const {desktopWindow,stop,chooseOfflineModel,verifyBaseConversation,switchBundle,until,account,bindFixtureState}=require('./acceptance.cjs');

async function main() {
  const bundle=path.resolve(process.argv[2] || 'dist/CIOS-darwin-arm64/CIOS.app');
  const resources=path.join(bundle,'Contents/Resources');
  const home=fs.mkdtempSync(path.join(os.tmpdir(),'cios-platform-test-'));
  const launch=()=>_electron.launch({executablePath:path.join(bundle,'Contents/MacOS/CIOS'),args:['--cios-profile='+home]});
  let app;
  async function restartAfter(id,enabled) {
    await switchBundle(app,home,id,enabled);
    await stop(app);app=null;
    app=await launch();
    const page=await desktopWindow(app);
    await page.getByRole('button',{name:'账号菜单',exact:true}).filter({visible:true}).first().waitFor();
    return page;
  }
  async function modelTab(page) {
    await page.getByRole('button',{name:'账号菜单',exact:true}).filter({visible:true}).first().click();
    await page.getByRole('menuitem',{name:/设置/}).first().click();
    await page.getByRole('dialog').getByRole('button',{name:'模型',exact:true}).click();
  }
  const menu=()=>app.evaluate(({app})=>{
    const root=app.dock.getMenu()?.getMenuItemById('cios-tools');
    return root?.submenu.items.map(item=>item.label) || [];
  });
  try {
    execFileSync(path.join(resources,'python/bin/python3.12'),['-I','-B',path.join(resources,'engine/desktop/launch.py'),
      '--resources',resources,'--cios-profile',home]);
    const file=path.join(home,'profiles/cios/package.json');
    const manifest=JSON.parse(fs.readFileSync(file,'utf8'));
    manifest.dsh.profile.bundles=manifest.dsh.profile.bundles.filter(id=>id!=='cios-workbench');
    fs.writeFileSync(file,JSON.stringify(manifest));
    app=await launch();
    let page=await desktopWindow(app);
    await page.getByRole('button',{name:'账号菜单',exact:true}).filter({visible:true}).first().waitFor();
    await chooseOfflineModel(app,page,'Qwen2.5-1.5B-Instruct Q4_K_M');
    assert.equal(await page.getByRole('navigation',{name:'账户管理'}).count(),0);
    await verifyBaseConversation(page);
    assert.equal(fs.existsSync(path.join(home,'workspace/cios.sqlite3')),false);
    assert.equal(fs.existsSync(path.join(home,'workspace/enterprise/cios.sqlite3')),false);
    console.log('通过：基座在没有工作台和业务数据库时保存模型，用普通离线对话算出 12。');
    page=await restartAfter('cios-workbench',true);
    await page.getByRole('navigation',{name:'账户管理'}).waitFor();
    page=await restartAfter('cios-platform-models',false);
    await page.getByRole('navigation',{name:'账户管理'}).waitFor();
    await until(async()=>(await menu()).includes('连接已有 CIOS 目录…'),'工作台菜单没有独立加载');
    assert.ok(!(await menu()).includes('导入离线模型…'));
    assert.ok(!(await menu()).includes('模型配置…'));
    await modelTab(page);
    assert.equal(await page.getByRole('region',{name:'基座默认模型'}).count(),0);
    await page.keyboard.press('Escape');
    bindFixtureState(app,path.join(home,'workspace'));
    const member=await account(app,page,'family','synthetic-alice');
    const status=await member.run(async()=>{
      const json=async url=>(await fetch(url)).json();
      const {csrfToken}=await json('/api/session');
      const {groups}=await json('/api/groups');
      const url='/api/groups/'+groups[0].id;
      const {members}=await json(url+'/members');
      const bob=members.find(m=>m.username==='synthetic-bob');
      const response=await fetch(url+'/plans/preview',{method:'POST',referrerPolicy:'same-origin',
        headers:{'Content-Type':'application/json','X-CSRFToken':csrfToken},
        body:JSON.stringify({goal:'两人核对各自的合成库存。',participants:[bob.id]})});
      return response.status;
    });
    assert.equal(status,503,'停用离线插件后，旧的默认值不能继续发起推理');
    console.log('模型插件停用后设置卡和原生菜单退出。工作台可登录，调用停用模型得到 503。');
    page=await restartAfter('cios-platform-models',true);
    await modelTab(page);
    const current='当前模型 · CIOS 离线 / Qwen2.5-1.5B-Instruct Q4_K_M';
    await page.getByText(current,{exact:true}).waitFor();
    await page.keyboard.press('Escape');
    page=await restartAfter('cios-desktop-shell',false);
    await page.getByRole('navigation',{name:'账户管理'}).waitFor();
    await modelTab(page);
    await page.getByText(current,{exact:true}).waitFor();
    assert.deepEqual(await menu(),[]);
    await page.keyboard.press('Escape');
    page=await restartAfter('cios-desktop-shell',true);
    await until(async()=>(await menu()).includes('模型配置…') && (await menu()).includes('连接已有 CIOS 目录…'),'桌面插件恢复后菜单缺失');
    const labels=(await menu()).filter(Boolean);
    assert.equal(new Set(labels).size,labels.length);
    console.log('桌面插件停用后上游桌面、工作台和模型设置可用，恢复后菜单各加载一次，原默认值保留。');
  } finally {
    if(app)await stop(app);
    fs.rmSync(home,{recursive:true,force:true});
  }
}
main().catch(error=>{console.error(error);process.exitCode=1;});
