'use strict';
const form = document.querySelector('form'), fields = form.elements, submit = form.querySelector('button');
async function initialize() {
  submit.disabled = true;
  const domains = await window.ciosLogin.domains();
  for (const option of [...fields.domain.options]) if (!domains.includes(option.value)) option.remove();
  submit.disabled = !fields.domain.value;
}
initialize().catch(() => { fields[fields.length-1].value = '无法连接数据目录。'; });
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
