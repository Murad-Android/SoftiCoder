'use strict';

const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('electronAPI', {
  openFolder: ()       => ipcRenderer.invoke('dialog:openFolder'),
  saveFile:   (opts)   => ipcRenderer.invoke('dialog:saveFile', opts),
  confirm:    (msg)    => ipcRenderer.invoke('dialog:confirm', msg),
});
