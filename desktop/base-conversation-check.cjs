async function verifyBaseConversation(page) {
  await page.getByRole('button',{name:/新建会话|新会话/}).filter({visible:true}).first().click();
  const welcome=page.getByText('探索未至之境',{exact:true});
  await welcome.waitFor();
  await page.getByRole('button',{name:/Qwen2.5-1.5B-Instruct Q4_K_M/}).filter({visible:true}).first().waitFor();
  const input=page.locator('[data-composer-input][contenteditable=true]:visible');
  const question='只用阿拉伯数字回答，7 加 5 等于多少？';
  // Opening a workspace can replace the previous draft editor. Submit only from the ready blank view.
  for (let attempt=0;attempt<2;attempt++) {
    if(!await welcome.isVisible())break;
    await input.fill(question);
    await input.press('Enter');
    if(await welcome.waitFor({state:'hidden',timeout:5000}).then(()=>true,()=>false))break;
  }
  await welcome.waitFor({state:'hidden',timeout:10000});
  const answer=page.locator('p').filter({hasText:/\b12\b/}).last();
  await answer.waitFor({timeout:150000}).catch(async error=>{
    throw Error(error.message+' · '+(await page.locator('body').innerText()).slice(-700));
  });
}
module.exports={verifyBaseConversation};
