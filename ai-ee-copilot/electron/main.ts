import { app, BrowserWindow, ipcMain, dialog } from 'electron'
import { spawn, ChildProcess } from 'child_process'
import path from 'path'
import http from 'http'

// Python backend process reference
let pythonProcess: ChildProcess | null = null
const PYTHON_PORT = 8777
const PYTHON_URL = `http://localhost:${PYTHON_PORT}`

// The built files are in dist-electron
const DIST_ELECTRON = path.join(__dirname)
const DIST = path.join(DIST_ELECTRON, '../dist')

// Vite dev server URL
const VITE_DEV_SERVER_URL = process.env['VITE_DEV_SERVER_URL']

async function ensureBackendAlive(): Promise<void> {
  // Only try to connect — never spawn a backend
  // The backend should be started externally (start.bat or manual)
  for (let i = 0; i < 10; i++) {
    try {
      await new Promise<void>((resolve, reject) => {
        const req = http.get(`${PYTHON_URL}/health`, (res) => {
          if (res.statusCode === 200) {
            resolve()
          } else {
            reject(new Error(`Status ${res.statusCode}`))
          }
        })
        req.on('error', reject)
        req.setTimeout(2000, () => { req.destroy(); reject(new Error('timeout')) })
      })
      console.log('[Python] Backend is ready')
      return
    } catch {
      console.log(`[Python] Waiting for backend (attempt ${i + 1}/10)...`)
      await new Promise(r => setTimeout(r, 1000))
    }
  }
  console.log('[Python] WARNING: Backend not detected. Start it manually: cd backend && python main.py')
}

function createWindow() {
  const mainWindow = new BrowserWindow({
    width: 1400,
    height: 900,
    minWidth: 1000,
    minHeight: 680,
    title: 'AI电子工程师副驾驶',
    icon: path.join(__dirname, '../resources/icon.ico'),
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: false,
    },
    show: false,
  })

  mainWindow.once('ready-to-show', () => {
    mainWindow.show()
  })

  if (VITE_DEV_SERVER_URL) {
    mainWindow.loadURL(VITE_DEV_SERVER_URL)
  } else {
    mainWindow.loadFile(path.join(DIST, 'index.html'))
  }
}

// App lifecycle
app.whenReady().then(async () => {
  // Wait for backend — user must start it separately
  await ensureBackendAlive()
  createWindow()

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createWindow()
    }
  })
})

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    app.quit()
  }
})

// IPC Handlers
ipcMain.handle('open-file-dialog', async (_event, options) => {
  const result = await dialog.showOpenDialog({
    properties: ['openFile', 'multiSelections'],
    filters: options?.filters || [
      { name: 'Support Files', extensions: ['xlsx', 'xls', 'csv', 'pdf', 'png', 'jpg', 'jpeg', 'gbr', 'zip'] },
      { name: 'All Files', extensions: ['*'] },
    ],
  })
  return result
})

ipcMain.handle('get-python-url', () => {
  return PYTHON_URL
})

ipcMain.handle('get-app-version', () => {
  return app.getVersion()
})

ipcMain.handle('get-user-data-path', () => {
  return app.getPath('userData')
})
