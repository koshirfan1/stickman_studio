const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('api', {
  pythonRequest: (endpoint, method = 'POST', body) =>
    ipcRenderer.invoke('python-request', { endpoint, method, body }),

  // Helper: generate video
  generateVideo: (payload) =>
    ipcRenderer.invoke('python-request', {
      endpoint: '/generate',
      method: 'POST',
      body: payload,
    }),

  // Helper: get status
  getStatus: (jobId) =>
    ipcRenderer.invoke('python-request', {
      endpoint: `/status/${jobId}`,
      method: 'GET',
    }),

  // Helper: list voices
  getVoices: () =>
    ipcRenderer.invoke('python-request', {
      endpoint: '/voices',
      method: 'GET',
    }),

  // Helper: list themes
  getThemes: () =>
    ipcRenderer.invoke('python-request', {
      endpoint: '/themes',
      method: 'GET',
    }),

  // Health check
  health: () =>
    ipcRenderer.invoke('python-request', {
      endpoint: '/health',
      method: 'GET',
    }),
});