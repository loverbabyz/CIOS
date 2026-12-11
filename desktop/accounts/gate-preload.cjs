const {contextBridge, ipcRenderer} = require('electron');
contextBridge.exposeInMainWorld('ciosLogin', {
  domains: () => ipcRenderer.invoke('cios:login-domains'),
  createEnterprise: () => ipcRenderer.invoke('cios:create-enterprise'),
  submit: data => ipcRenderer.invoke('cios:login', data)
});
