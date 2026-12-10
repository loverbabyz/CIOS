const {contextBridge, ipcRenderer} = require('electron');
contextBridge.exposeInMainWorld('ciosLogin', {
  domains: () => ipcRenderer.invoke('cios:login-domains'),
  submit: data => ipcRenderer.invoke('cios:login', data)
});
