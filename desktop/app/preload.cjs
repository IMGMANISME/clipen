// What a page in the window may ask of the app. The app's own first screens drive its setup; the workbench, a page
// from Clipen's local server, may only ask to change AI, to install or sign in to one, to get an update, to show what was downloaded, to report a
// problem, or to follow its language. The main process checks who is asking.
const { contextBridge, ipcRenderer } = require('electron')

if (location.protocol === 'file:') {
  contextBridge.exposeInMainWorld('clipen', {
    view: () => ipcRenderer.invoke('view'),
    onView: (listener) => ipcRenderer.on('view', (_, view) => listener(view)),
    do: (action, id) => ipcRenderer.send('do', action, id),
  })
} else if (location.protocol === 'http:' && location.hostname === 'localhost') {
  // What the page kept while the app used another port, handed over once, before the page looks for it.
  for (const [key, value] of Object.entries(ipcRenderer.sendSync('kept') ?? {})) {
    if (localStorage.getItem(key) === null) localStorage.setItem(key, value)
  }
  contextBridge.exposeInMainWorld('clipenApp', {
    tookAI: (provider) => ipcRenderer.send('workbench', 'took-ai', provider),
    changeAI: (provider, model) => ipcRenderer.invoke('change-ai', provider, model),
    changeFolder: (then) => ipcRenderer.send('workbench', 'change-folder', then),
    getAI: (step, provider) => ipcRenderer.send('workbench', step, provider),
    getUpdate: () => ipcRenderer.send('workbench', 'get-update'),
    setLanguage: (language) => ipcRenderer.send('workbench', 'language', language),
    setLook: (look) => ipcRenderer.send('workbench', 'look', look),
    report: () => ipcRenderer.send('workbench', 'report'),
    files: () => ipcRenderer.send('workbench', 'files'),
    update: () => ipcRenderer.invoke('update'),
    onUpdate: (listener) => ipcRenderer.on('update', (_, update) => listener(update)),
  })
}
