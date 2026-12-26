'use strict'
const { contextBridge, ipcRenderer } = require('electron')
contextBridge.exposeInMainWorld('panel', {
  finish: value => ipcRenderer.send('panel-finish', value),
  listen: listener => ipcRenderer.on('panel-state', (_, value) => listener(value)),
})
