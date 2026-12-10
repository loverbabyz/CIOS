// An isolated DSH profile, official provider and real authenticated CIOS planning endpoint.
// Pass two GGUF paths to run both model versions, or omit both for deterministic transport tests.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const http = require('node:http');
const {spawn} = require('node:child_process');
const {randomUUID} = require('node:crypto');
const {setTimeout:delay} = require('node:timers/promises');
const {_electron,request} = require('playwright-core');
const {account,bindFixtureState,openReport} = require('./acceptance.cjs');
const [bundleArg,firstModel,secondModel] = process.argv.slice(2);
if (!bundleArg || Boolean(firstModel)!==Boolean(secondModel)) throw Error('Usage: node desktop/test_provider_desktop.cjs CIOS.app [first.gguf second.gguf]');
const resources=path.join(path.resolve(bundleArg),'Contents/Resources');
const ids=['cios-test-one','cios-test-two'];
const fixtureGoal='请两位成员分别核对合成纸杯和纸袋库存，列出数量。';
const notes=['甲成员的合成纸杯为 36 个。','乙成员的合成纸袋为 28 个。'];
const consents=new Set();
const records=[];
let attempts=0;

function infer(model,messages,payload) {
  if (!firstModel) {
    if(payload.source) return Promise.resolve(JSON.stringify({summary:payload.source}));
    if(payload.passages) return Promise.resolve(JSON.stringify({passage:'1',verdict:'supported',reason:'合成数量有原文依据'}));
    return Promise.resolve(JSON.stringify({step1:{task:'核对合成纸杯库存',criterion:'列出纸杯数量'},
      step2:{task:'核对合成纸袋库存',criterion:'列出纸袋数量'}}));
  }
  const program=[
    'import json,sys','from llama_cpp import Llama','messages=json.load(sys.stdin)',
    'schema=json.loads(messages[0]["content"].split("JSON Schema 的 JSON 对象。\\n")[-1])',
    'model=Llama(model_path=sys.argv[1],n_ctx=2048,n_gpu_layers=0,verbose=False)',
    'result=model.create_chat_completion(messages=messages,temperature=0,max_tokens=512,response_format={"type":"json_object","schema":schema})',
    'print(result["choices"][0]["message"]["content"])'
  ].join('\n');
  return new Promise((resolve,reject)=>{
    const child=spawn(path.join(resources,'python/bin/python3.12'),['-I','-B','-c',program,model],
      {stdio:['pipe','pipe','ignore'],timeout:85000,env:{PATH:'/usr/bin:/bin',LANG:'en_US.UTF-8'}});
    let output='';
    child.stdout.on('data',chunk=>{output+=chunk;});
    child.on('error',reject);
    child.on('close',code=>code===0?resolve(output.trim()):reject(Error('GGUF inference failed')));
    child.stdin.end(JSON.stringify(messages));
  });
}

async function listen() {
  const server=http.createServer(async(req,res)=>{
    attempts++;
    try {
      assert.equal(req.url,'/v1/chat/completions');
      assert.equal(req.method,'POST');
      let raw=''; for await(const chunk of req) raw+=chunk;
      const body=JSON.parse(raw);
      assert.ok(ids.includes(body.model));
      assert.equal(body.tools?.length || 0,0);
      const last=body.messages.at(-1);
      assert.equal(last.role,'user');
      const payload=JSON.parse(last.content);
      let kind='plan';
      if(payload.source || payload.passages) {
        kind=payload.source?'execute':'review';
        assert.equal(body.model,ids[0],'existing task must keep model A');
        assert.equal(consents.size,2,'private input before both grants');
        const source=payload.source || Object.values(payload.passages).join('');
        assert.ok(notes.includes(source));
        assert.ok(!last.content.includes(notes.find(item=>item!==source)),'peer input leaked');
      } else assert.deepEqual(payload,{goal:fixtureGoal,members:2});
      // pi-ai normalizes the system role for different OpenAI-compatible protocols.
      const messages=[{role:'system',content:body.messages[0].content},last];
      const answer=await infer(body.model===ids[0]?firstModel:secondModel,messages,payload);
      records.push({model:body.model,kind});
      const base={id:'chatcmpl-cios-fixture',object:'chat.completion.chunk',created:1,model:body.model};
      res.writeHead(200,{'content-type':'text/event-stream'});
      for(const [delta,reason] of [[{role:'assistant',content:answer},null],[{},'stop']])
        res.write('data: '+JSON.stringify({...base,choices:[{index:0,delta,finish_reason:reason}]})+'\n\n');
      res.end('data: [DONE]\n\n');
    } catch (err) {
      console.error('Synthetic provider rejected request:',err.message);
      res.writeHead(400);res.end();
    }
  });
  await new Promise((resolve,reject)=>{server.once('error',reject);server.listen(0,'127.0.0.1',resolve);});
  return server;
}

async function run() {
  const home=fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(),'cios-model-test-')));
  const profile=path.join(home,'profiles/cios');
  const server=await listen();
  let app,page,client,csrf,space,group,peer;
  const call=async(method,url,body)=>{
    const response=await client[method](url,{...(body?{data:body}:{}),headers:{'X-CSRFToken':csrf || ''}});
    return {code:response.status(),data:await response.json()};
  };
  async function stop() {
    if(client) await client.dispose();
    if(!app) return;
    const child=app.process();
    const exited=new Promise(resolve=>child.once('exit',resolve));
    await app.evaluate(({app,dialog})=>{dialog.showMessageBox=async()=>({response:0});setTimeout(()=>app.quit(),10);});
    await Promise.race([exited,delay(8000)]);
    if(child.exitCode===null && child.signalCode===null) await app.close();
    app=null;
  }
  async function boot(model,enabled=true) {
    fs.mkdirSync(profile,{recursive:true,mode:0o700});
    const route={api:'openai-completions',baseURL:'http://127.0.0.1:'+server.address().port+'/v1',
      apiKeyEnv:'CIOS_PROVIDER_TEST_KEY',models:ids.map(id=>({id,name:id}))};
    fs.writeFileSync(path.join(profile,'cordis.patch.yml'),JSON.stringify([
      {id:'llm-pi-ai',config:{providers:enabled?{'cios-fixture':route}:{}}},
      {id:'agent-default-model',config:{provider:'cios-fixture',model}}
    ]));
    // Only this disposable profile and its loopback fixture receive the placeholder credential.
    app=await _electron.launch({executablePath:path.join(path.resolve(bundleArg),'Contents/MacOS/CIOS'),
      args:['--cios-profile='+home],env:{HOME:home,PATH:'/usr/bin:/bin:/usr/sbin',
        TMPDIR:os.tmpdir(),LANG:'en_US.UTF-8',CIOS_PROVIDER_TEST_KEY:'synthetic-no-access'},timeout:90000});
    bindFixtureState(app,path.join(home,'workspace'));
    await app.firstWindow();
    page=null;
    for(let n=0;n<240 && !page;n++) {
      page=app.windows().find(win=>win.url().startsWith('dsh-app://app/'));
      if(!page)await delay(250);
    }
    assert.ok(page,'DSH main window');
    await page.getByRole('navigation',{name:'账户管理'}).waitFor({timeout:90000});
    const info=await page.evaluate(async()=> (await fetch('/cios/domains/family')).json());
    const origin=new URL(info.url).origin;
    assert.equal(new URL(origin).hostname,'127.0.0.1');
    client=await request.newContext({baseURL:origin,extraHTTPHeaders:{Origin:origin},timeout:100000});
    csrf=(await call('get','/api/session')).data.csrfToken;
    const password=fs.readFileSync(path.join(home,'workspace/config/alice.password'),'utf8').trim();
    const login=await call('post','/api/login',{username:'synthetic-alice',password});
    assert.equal(login.code,200);csrf=login.data.csrfToken;
    space=(await call('get','/api/me')).data.space;
    group=(await call('get','/api/groups')).data.groups[0].id;
    peer=(await call('get','/api/groups/'+group+'/members')).data.members.find(m=>m.username==='synthetic-bob').id;
  }
  const pref=()=>'/api/spaces/'+space+'/model-preference';
  const preview=()=>call('post','/api/groups/'+group+'/plans/preview',{goal:fixtureGoal,participants:[peer]});
  async function selectAndPlan(model) {
    const status=await call('get',pref());
    const route=status.data.available;
    assert.ok(route,'DSH exposes the configured provider and model');
    assert.equal(route.name,'DSH · cios-fixture / '+model);
    assert.match(route.digest,/^[0-9a-f]{64}$/);
    if(model===ids[0]) {
      await account(app,page,'family','synthetic-alice');
    }
    if(model===ids[1])await page.getByRole('button',{name:'CIOS 工作台',exact:true}).last().click();
    const member=await account(app,page,'family','synthetic-alice');
    await member.click('工作台首页');
    await member.click('协作模型授权');
    await member.wait('确认用于我发起的协作');
    assert.ok(await member.run(name=>document.querySelector('dialog').innerText.includes(name),route.name));
    await member.click('确认用于我发起的协作');
    await member.wait('已保存本账号的模型授权');
    const result=await preview();
    assert.equal(result.code,200,'planning via '+model);
    assert.equal(result.data.model,route.name);assert.equal(result.data.steps.length,2);
    assert.deepEqual(records.at(-1),{model,kind:'plan'});
    console.log('PASS',model,firstModel?'GGUF inference':'deterministic transport fixture','authorized two-member plan');
    return {digest:route.digest,ticket:result.data.ticket};
  }
  async function executeApprovedMission(mission,digest) {
    const root='/api/groups/'+group+'/missions/'+mission;
    // Keep the real independent CIOS logins and CSRF sessions continuous throughout authorization.
    const origin=new URL(await client.get('/api/session').then(r=>r.url())).origin;
    const bob=await request.newContext({baseURL:origin,extraHTTPHeaders:{Origin:origin},timeout:100000});
    let bobToken=(await (await bob.get('/api/session')).json()).csrfToken;
    const bobCall=async(method,url,body)=>{
      const r=await bob[method](url,{...(body?{data:body}:{}),headers:{'X-CSRFToken':bobToken}});
      return {code:r.status(),data:await r.json()};
    };
    try {
      const password=fs.readFileSync(path.join(home,'workspace/config/bob.password'),'utf8').trim();
      const login=await bobCall('post','/api/login',{username:'synthetic-bob',password});
      assert.equal(login.code,200);bobToken=login.data.csrfToken;
      const paths=[call,bobCall];
      const own=r=>r.data.participants.find(p=>p.mine);
      for (let i=0;i<paths.length;i++) {
        const actor=paths[i];
        const ownSpace=(await actor('get','/api/me')).data.space;
        const source=await actor('post','/api/spaces/'+ownSpace+'/resources',{text:i===0?'合成草稿，待更换。':notes[i]});
        assert.equal(source.code,201);
        let sourceId=source.data.id;
        if(i===0) {
          const member=await account(app,page,'family','synthetic-alice');
          await openReport(member,fixtureGoal);
          await member.click('授权我的 Agent');
          await member.wait('确认授权本次任务');
          await member.run(id=>{
            const form=document.querySelector('dialog form');
            form.querySelector('select').value=id;
            form.querySelector('select').dispatchEvent(new Event('change'));
            form.querySelector('input[required]').click();
          },sourceId);
          assert.ok(await member.run(()=>document.querySelector('dialog input[required]').checked));
          await member.click('新增本次资料');
          await member.run(text=>{document.querySelector('dialog textarea').value=text;},notes[i]);
          await member.click('保存到我的空间');
          await member.wait('请核对原文，再确认本次授权');
          assert.equal(await member.run(()=>document.querySelector('dialog input[required]').checked),false);
          assert.equal(await member.run(()=>document.querySelector('dialog pre').textContent),notes[i]);
          sourceId=await member.run(()=>document.querySelector('dialog select').value);
          assert.ok(sourceId && sourceId!==source.data.id);
          assert.equal(attempts,2,'saving a private input must not call the provider');
          await member.run(()=>document.querySelector('dialog').close());
        }
        const report=await actor('get',root);
        assert.equal(report.data.providerConsent,digest);
        const grant={revision:own(report).revision,source:sourceId,review:'yes'};
        assert.equal((await actor('post',root+'/agent/authorize',grant)).code,403);
        if(i===1) {
          assert.equal((await call('post',root+'/agent/dispatch',{reportVersion:report.data.reportVersion})).code,409);
          assert.equal(attempts,2);
        }
        assert.equal((await actor('post',root+'/agent/authorize',{...grant,providerConsent:digest})).code,200);
        consents.add(i);
      }
      for(const actor of paths) {
        const report=await actor('get',root);
        assert.equal((await actor('post',root+'/agent/execute',{revision:own(report).revision})).code,200);
        const reviewed=own(await actor('get',root));
        assert.equal(reviewed.phase,'done');
        assert.ok(reviewed.assessment);
        assert.equal((await actor('post',root+'/agent/share',{revision:reviewed.revision,state:'ready'})).code,200);
      }
      const completed=await call('get',root);
      assert.equal(completed.data.outcome,'complete');
      const version=completed.data.reportVersion;
      assert.equal((await call('post',root+'/accept-report',{reportVersion:version})).code,200);
      assert.equal((await bobCall('get',root)).data.receipt.version,version);
      assert.deepEqual(records.slice(2),['execute','review','execute','review'].map(kind=>({model:ids[0],kind})));
      console.log('PASS original model executed and reviewed two individually authorized sources after default switch; both members see the signed version');
    } finally {await bob.dispose();}
  }
  async function nativeSettingsAndSelection() {
    await page.getByRole('button',{name:'账号菜单',exact:true}).filter({visible:true}).first().click();
    await page.getByRole('menuitem',{name:/设置/}).first().click();
    const dialog=page.getByRole('dialog').last();
    await dialog.getByRole('button',{name:'模型',exact:true}).click();
    await dialog.getByRole('button',{name:'添加模型提供商',exact:true}).click();
    await dialog.getByRole('tab',{name:'自定义模型 API'}).click();
    for(const name of ['Provider ID','API 地址','API 协议'])
      await dialog.getByLabel(name,{exact:true}).filter({visible:true}).last().waitFor();
    // Compare the plugin field with the official provider editor in the same mounted theme.
    const defaults=dialog.getByRole('region',{name:'基座默认模型'});
    const protocol=dialog.getByLabel('API 协议',{exact:true}).filter({visible:true}).last();
    const controlStyle=element=>{
      const style=getComputedStyle(element);
      return [style.height,style.borderRadius,style.backgroundColor,style.color,style.fontSize,style.appearance];
    };
    for(const scheme of ['light','dark']) {
      await page.emulateMedia({colorScheme:scheme});
      const reference=await protocol.evaluate(controlStyle);
      for(const name of ['默认提供方','默认模型']) {
        const field=defaults.getByRole('combobox',{name,exact:true});
        assert.deepEqual(await field.evaluate(controlStyle),reference,'模型选择与同页提供方选择框应使用相同外观');
      }
    }
    await page.emulateMedia({colorScheme:null});
    console.log('PASS DSH settings → 模型 → 添加模型提供商 → 自定义模型 API');
    await page.keyboard.press('Escape');
    if(await dialog.isVisible())await page.keyboard.press('Escape');
    await page.getByRole('button',{name:/新建会话|新会话/}).filter({visible:true}).first().click();
    await page.getByRole('button',{name:/^(请选择模型|选择模型，当前)/}).filter({visible:true}).first().click();
    const drill=page.getByRole('menuitem',{name:/^模型/});
    if(await drill.count())await drill.first().click();
    await page.getByRole('menuitemradio',{name:ids[1],exact:true}).click();
    for(let attempt=0;attempt<25;attempt++) {
      if((await call('get',pref())).data.available?.name.endsWith(ids[1])) {
        console.log('PASS model selection in an ordinary DSH conversation saved the profile default');
        return;
      }
      await delay(200);
    }
    throw Error('DSH model selection did not persist as the default');
  }
  try {
    await boot(ids[0]);const first=await selectAndPlan(ids[0]);
    const published=await call('post','/api/groups/'+group+'/plans/publish',{ticket:first.ticket,requestId:randomUUID(),days:'1'});
    assert.equal(published.code,201);
    await nativeSettingsAndSelection();
    assert.equal((await preview()).code,409,'changed default requires a new selection for new plans');
    assert.equal(attempts,1);
    const second=await selectAndPlan(ids[1]);assert.notEqual(first.digest,second.digest);
    await executeApprovedMission(published.data.id,first.digest);await stop();
    await boot(ids[1],false);
    assert.equal((await call('get',pref())).data.available,null);
    assert.ok([409,503].includes((await preview()).code));
    assert.equal(attempts,6);
    assert.equal(records.length,6);
    console.log('PASS changed default refused, disabled provider refused, no extra requests');
  } finally {
    try {await stop();} finally {server.close();fs.rmSync(home,{recursive:true,force:true});}
  }
}
run().catch(err=>{console.error(err);process.exitCode=1;});
