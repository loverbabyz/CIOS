// A bare CIOS base can save and run a GGUF before any business domain exists.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const {execFileSync}=require('node:child_process');
const {_electron}=require('playwright-core');
const {desktopWindow,stop,chooseOfflineModel,verifyBaseConversation}=require('./acceptance.cjs');

async function main() {
  const bundle=path.resolve(process.argv[2] || 'dist/CIOS-darwin-arm64/CIOS.app');
  const resources=path.join(bundle,'Contents/Resources');
  const home=fs.mkdtempSync(path.join(os.tmpdir(),'cios-platform-test-'));
  let app;
  try {
    execFileSync(path.join(resources,'python/bin/python3.12'),['-I','-B',path.join(resources,'engine/desktop/launch.py'),
      '--resources',resources,'--cios-profile',home]);
    const file=path.join(home,'profiles/cios/package.json');
    const manifest=JSON.parse(fs.readFileSync(file,'utf8'));
    manifest.dsh.profile.bundles=manifest.dsh.profile.bundles.filter(id=>id!=='cios-workbench');
    fs.writeFileSync(file,JSON.stringify(manifest));
    app=await _electron.launch({executablePath:path.join(bundle,'Contents/MacOS/CIOS'),args:['--cios-profile='+home]});
    const page=await desktopWindow(app);
    await page.getByRole('button',{name:'账号菜单',exact:true}).filter({visible:true}).first().waitFor();
    await chooseOfflineModel(app,page,'Qwen2.5-1.5B-Instruct Q4_K_M');
    assert.equal(await page.getByRole('navigation',{name:'成员工作台'}).count(),0);
    await verifyBaseConversation(page);
    assert.equal(fs.existsSync(path.join(home,'workspace/cios.sqlite3')),false);
    assert.equal(fs.existsSync(path.join(home,'workspace/enterprise/cios.sqlite3')),false);
    console.log('通过：基座在没有工作台和业务数据库时保存模型，用普通离线对话算出 12。');
  } finally {
    if(app)await stop(app);
    fs.rmSync(home,{recursive:true,force:true});
  }
}
main().catch(error=>{console.error(error);process.exitCode=1;});
