'use strict';
const form = document.querySelector('form'), fields = form.elements, submit = form.querySelector('button');
const create = document.getElementById('create-enterprise');
async function initialize() {
  submit.disabled = true;
  const domains = await window.ciosLogin.domains();
  fields.domain.replaceChildren(...domains.map(id => new Option(id === 'enterprise' ? '企业域' : '家庭域', id)));
  create.hidden = domains.includes('enterprise');
  submit.disabled = !fields.domain.value;
}
initialize().catch(() => { form.querySelector('output').value = '无法连接数据目录。'; });
create.addEventListener('click', async () => {
  create.disabled = true;
  try {
    const result = await window.ciosLogin.createEnterprise();
    await initialize();
    if (!result.ok) { form.querySelector('output').value = result.error; return; }
    fields.domain.value = 'enterprise';
    fields.username.value = 'synthetic-reviewer';
    form.querySelector('output').value = '已创建 synthetic-reviewer 和 synthetic-analyst。两份初始密码分别保存在 ' +
      result.config + ' 中的 reviewer.password 和 analyst.password。';
  } catch { form.querySelector('output').value = '创建失败，请重新打开登录窗口核对。'; }
  finally { create.disabled = false; }
});
form.addEventListener('submit', async event => {
  event.preventDefault();
  if (submit.disabled) return;
  submit.disabled = true;
  const password = fields.password.value;
  fields.password.value = '';
  form.querySelector('output').value = '正在验证账号…';
  try {
    const response = await window.ciosLogin.submit({domain:fields.domain.value, username:fields.username.value, password, remember:fields.remember.checked});
    form.querySelector('output').value = response.ok ? '正在打开你的桌面…' : response.error;
    if (!response.ok) { submit.disabled = false; fields.password.focus(); }
  } catch { form.querySelector('output').value = '暂时无法打开桌面，请重试。'; submit.disabled = false; }
});
