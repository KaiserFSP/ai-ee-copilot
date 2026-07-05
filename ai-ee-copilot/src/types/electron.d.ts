/// <reference types="vite/client" />

interface ElectronAPI {
  openFileDialog: (options?: any) => Promise<{
    canceled: boolean
    filePaths: string[]
  }>
  getPythonUrl: () => Promise<string>
  getAppVersion: () => Promise<string>
  getUserDataPath: () => Promise<string>
  platform: string
}

interface Window {
  electronAPI?: ElectronAPI
}
