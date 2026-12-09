const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('api', {
  pythonRequest: (endpoint, method = 'POST', body) =>
    ipcRenderer.invoke('python-request', { endpoint, method, body }),

  health: () =>
    ipcRenderer.invoke('python-request', { endpoint: '/health', method: 'GET' }),

  getVoices: () =>
    ipcRenderer.invoke('python-request', { endpoint: '/voices', method: 'GET' }),

  getThemes: () =>
    ipcRenderer.invoke('python-request', { endpoint: '/themes', method: 'GET' }),

  getOptions: () =>
    ipcRenderer.invoke('python-request', { endpoint: '/options', method: 'GET' }),

  getConfig: () =>
    ipcRenderer.invoke('python-request', { endpoint: '/config', method: 'GET' }),

  saveConfig: (cfg) =>
    ipcRenderer.invoke('python-request', { endpoint: '/config', method: 'POST', body: cfg }),

  testAi: (cfg) =>
    ipcRenderer.invoke('python-request', { endpoint: '/ai/test', method: 'POST', body: cfg }),

  aiDirect: (payload) =>
    ipcRenderer.invoke('python-request', { endpoint: '/ai/direct', method: 'POST', body: payload }),

  aiEdit: (payload) =>
    ipcRenderer.invoke('python-request', { endpoint: '/ai/edit', method: 'POST', body: payload }),

  aiIdeas: (payload) =>
    ipcRenderer.invoke('python-request', { endpoint: '/ai/ideas', method: 'POST', body: payload }),

  aiFromTranscript: (payload) =>
    ipcRenderer.invoke('python-request', { endpoint: '/ai/from_transcript', method: 'POST', body: payload }),

  splitScript: (script) =>
    ipcRenderer.invoke('python-request', { endpoint: '/split_script', method: 'POST', body: { script } }),

  transcribeAudio: (payload) =>
    ipcRenderer.invoke('python-request', { endpoint: '/transcribe', method: 'POST', body: payload }),

  previewFrame: (payload) =>
    ipcRenderer.invoke('python-request', { endpoint: '/preview', method: 'POST', body: payload }),

  generateVideo: (payload) =>
    ipcRenderer.invoke('python-request', { endpoint: '/generate', method: 'POST', body: payload }),

  getElevenVoices: () =>
    ipcRenderer.invoke('python-request', { endpoint: '/eleven/voices', method: 'GET' }),

  getElevenModels: () =>
    ipcRenderer.invoke('python-request', { endpoint: '/eleven/models', method: 'GET' }),

  testEleven: (payload) =>
    ipcRenderer.invoke('python-request', { endpoint: '/eleven/test', method: 'POST', body: payload }),

  testGemini: (payload) =>
    ipcRenderer.invoke('python-request', { endpoint: '/gemini/test', method: 'POST', body: payload }),

  getStatus: (jobId) =>
    ipcRenderer.invoke('python-request', { endpoint: `/status/${jobId}`, method: 'GET' }),

  // Native Electron dialogs & filesystem
  openFileDialog: (opts) => ipcRenderer.invoke('dialog:openFile', opts),
  saveFileDialog: (opts) => ipcRenderer.invoke('dialog:saveFile', opts),
  openFolder: (filePath) => ipcRenderer.invoke('shell:openFolder', filePath),
  readJson: (filePath) => ipcRenderer.invoke('file:readJson', filePath),
  writeJson: (filePath, data) => ipcRenderer.invoke('file:writeJson', { filePath, data }),
});
