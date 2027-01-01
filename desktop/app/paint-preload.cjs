// The only things the sealed drawing page can ask for: keep a drawn frame, have the footage it will read made ready, say
// something, and say it is done.
const { contextBridge, ipcRenderer } = require('electron')

contextBridge.exposeInMainWorld('clipenPaint', {
  save: (index, name, bytes) => ipcRenderer.invoke('save', index, name, bytes),
  need: (wanted) => ipcRenderer.invoke('need', JSON.stringify(wanted)),
  say: (text) => ipcRenderer.send('told', String(text)),
  done: (answer) => ipcRenderer.send('done', JSON.parse(JSON.stringify(answer))),
})
