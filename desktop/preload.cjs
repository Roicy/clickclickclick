'use strict'
const { contextBridge, ipcRenderer } = require('electron')

const studio = {}
for (const action of ['open', 'save', 'image', 'capture', 'point', 'generate',
                      'run', 'record', 'stop', 'legacy', 'openFailures']) {
  studio[action] = async (...args) => {
    const reply = await ipcRenderer.invoke('studio', action, ...args)
    if (reply.error) throw new Error(reply.error)
    return reply.result
  }
}
studio.onEvent = callback => {
  const listener = (_, data) => callback(data)
  ipcRenderer.on('activity', listener)
  return () => ipcRenderer.removeListener('activity', listener)
}
contextBridge.exposeInMainWorld('studio', studio)
