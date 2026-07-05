import { contextBridge, ipcRenderer } from 'electron'

// Expose protected APIs to the renderer via contextBridge
contextBridge.exposeInMainWorld('electronAPI', {
  // File operations
  openFileDialog: (options?: any) => ipcRenderer.invoke('open-file-dialog', options),

  // App info
  getPythonUrl: () => ipcRenderer.invoke('get-python-url'),
  getAppVersion: () => ipcRenderer.invoke('get-app-version'),
  getUserDataPath: () => ipcRenderer.invoke('get-user-data-path'),

  // Platform info
  platform: process.platform,
})
