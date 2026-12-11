// The Harness invokes this adapter only for a session explicitly bound by a CIOS seat.
const {mkdirSync} = require('node:fs');
const path = require('node:path');
const {createRequire} = require('node:module');
const provider = 'cios-local';
const model = 'collaboration';
const uuid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

// These bundled context producers append user-role metadata after the actual human message.
const contextSources = new Set(['agent-instructions','runtime-context','skill-catalog','time-context']);
function humanGoal(messages) {
  const last = messages.findLast(m=>m.role !== 'developer' && m.role !== 'system'
    && !(m.role === 'user' && contextSources.has(m.source?.kind)));
  if (last?.role === 'user' && last.source?.kind === 'user' && last.source.principal === undefined
      && uuid.test(last.id) && last.content.length === 1 && last.content[0].type === 'text') return last;
}
exports.humanGoal = humanGoal;

exports.install = function install(ctx, home, resources) {
  // Resolve the class from the same signed Harness that owns ctx.llm.
  const upstream = createRequire(path.join(resources,'dsh/app.asar/package.json'));
  const {LlmAdapter} = upstream('@deepseek-ai/dsh-llm');
  const conversations = new Map();
  const pending = new Map();
  const fresh = '请从已登录的 CIOS 工作台打开原生协作对话。';
  const cwd = path.join(home,'cios-conversations');

  async function open(record,id,tracking) {
    if (!uuid.test(id) || conversations.has(id)) return;
    const now = Date.now();
    for (const [key,value] of conversations) if (value.expires<=now) conversations.delete(key);
    const chat = {record,ready:false,expires:now+3600000};
    conversations.set(id,chat);
    try {
      const dir = path.join(cwd,record.domain);
      mkdirSync(dir,{recursive:true,mode:0o700});
      const title = record.domain==='enterprise' ? 'CIOS 企业协作' : 'CIOS 家庭协作';
      const workspace = await ctx.workspaceRegistry.create(dir,title);
      const created = await ctx.sessionController.create({sessionId:id,workspaceId:workspace.id});
      if (created.sessionId !== id) throw Error('session mismatch');
      const {agent} = await ctx.sessionController.resolveAgent(id);
      await ctx.llm.resolveCallConfig({provider,model});
      agent.model.select({provider,model});
      await ctx.sessionController.rename({sessionId:id,title:tracking ? title+"进度" : title});
      chat.ready = true;
    } catch {
      conversations.delete(id);
      ctx.logger.warn('CIOS could not open the local collaboration session');
    }
  }

  function submit(record,session,message,goal,signal) {
    if (signal?.aborted) return Promise.reject(signal.reason);
    if (pending.has(message)) return Promise.resolve('这条消息正在处理，请在工作台查看进度。');
    return new Promise(resolve=>{
      function cancel() {
        record.child.stdin.write(JSON.stringify({message,cancel:true})+'\n');
        finish('已停止等待，请在工作台核对分发状态。');
      }
      function finish(text) {
        clearTimeout(timer);
        signal?.removeEventListener('abort',cancel);
        pending.delete(message);
        resolve(text);
      }
      const timer = setTimeout(cancel,150000);
      pending.set(message,{record,finish});
      signal?.addEventListener('abort',cancel,{once:true});
      record.child.stdin.write(JSON.stringify({chat:session,message,goal})+'\n',err=>{
        if(err)finish('工作台服务已退出，请重新打开协作对话。');
      });
    });
  }

  class Collaboration extends LlmAdapter {
    providerInfo() { return {id:provider,name:'CIOS 本机'}; }
    async listModels() { return [{provider,id:model,name:'CIOS 协作'}]; }
    async *stream(options) {
      const {messages,sessionId,signal} = options;
      signal?.throwIfAborted();
      let text = fresh;
      const chat = conversations.get(sessionId);
      // Auxiliary title/summary requests never dispatch. Only a human's latest durable message qualifies.
      if (options.purpose) text = 'CIOS 协作';
      else if (chat?.ready && chat.expires>Date.now() && options.model === model) {
        const last = humanGoal(messages);
        if (last) {
          const goal = last.content[0].text.trim();
          text = !goal || [...goal].length>160 ? '请用 1 至 160 个字描述一个协作目标。'
            : await submit(chat.record,sessionId,last.id,goal,signal);
        } else text = '请直接输入一条文字目标。日志和文件请在成员工作台中授权。';
      }
      signal?.throwIfAborted();
      yield {type:'block-start',index:0,blockType:'text'};
      yield {type:'text-delta',index:0,text};
      yield {type:'block-end',index:0,block:{type:'text',text}};
      yield {type:'finish',reason:{kind:'stop'}};
    }
  }
  ctx.llm.registerAdapter([provider],new Collaboration());
  return {
    event(record,event) {
      if (event.openChat) { void open(record,event.openChat,event.tracking); return true; }
      if (!event.message) return false;
      const job = pending.get(event.message);
      if (job?.record === record && typeof event.text === 'string') job.finish(event.text);
      return true;
    },
    ready(id) { return conversations.get(id)?.ready === true; },
    closed(record) {
      for (const [id,chat] of conversations) if (chat.record === record) conversations.delete(id);
      for (const job of pending.values()) if (job.record === record) job.finish(fresh);
    }
  };
};
