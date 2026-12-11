const assert = require('node:assert/strict');
const {test} = require('node:test');
const {randomUUID} = require('node:crypto');
const {humanGoal} = require('./domain-service/chat.cjs');

test('recognize the desktop user before RC5 context records',()=>{
  const human = {role:'user',source:{kind:'user'},id:randomUUID(),content:[{type:'text',text:'合成目标'}]};
  const context = ['agent-instructions','runtime-context','skill-catalog','time-context'].map(kind=>({
    role:'user', source:{kind}, id:randomUUID(), content:[{type:'text',text:'工作区提供的附加说明'}]
  }));
  assert.equal(humanGoal([human,...context]),human);
  assert.equal(humanGoal(context),undefined);
  for(const message of [
    {role:'assistant'}, {role:'tool'}, {...human,source:{kind:'retry'}},
    {...human,source:{kind:'user',principal:'another'}}, {...human,source:{kind:'unknown'}},
    {...human,id:undefined}, {...human,content:[{type:'file'}]}
  ]) assert.equal(humanGoal([human,message,...context]),undefined);
});
