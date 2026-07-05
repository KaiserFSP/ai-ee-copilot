/**
 * Auto-update module for the Electron app.
 * Checks for updates from the configured release server.
 */
import { app, dialog, BrowserWindow } from 'electron'
import { autoUpdater } from 'electron-updater'
import { EventEmitter } from 'events'

export class UpdateManager extends EventEmitter {
  private checking = false
  private downloadProgress = 0

  constructor() {
    super()
    this.configureAutoUpdater()
    this.setupEventHandlers()
  }

  private configureAutoUpdater() {
    // Configure auto-updater
    autoUpdater.autoDownload = false  // Ask user before downloading
    autoUpdater.autoInstallOnAppQuit = true
    autoUpdater.allowDowngrade = false
    autoUpdater.allowPrerelease = false

    // Set feed URL from publish config
    // In production, this comes from electron-builder.yml
    if (process.env.UPDATE_FEED_URL) {
      autoUpdater.setFeedURL({
        provider: 'generic',
        url: process.env.UPDATE_FEED_URL,
      })
    }
  }

  private setupEventHandlers() {
    autoUpdater.on('checking-for-update', () => {
      console.log('[Update] Checking for updates...')
      this.emit('status', 'checking')
    })

    autoUpdater.on('update-available', (info) => {
      console.log('[Update] Update available:', info.version)
      this.emit('status', 'available', info)
      // Automatically prompt user
      this.promptUpdate(info)
    })

    autoUpdater.on('update-not-available', (info) => {
      console.log('[Update] No update available')
      this.emit('status', 'not-available')
    })

    autoUpdater.on('download-progress', (progress) => {
      this.downloadProgress = progress.percent
      this.emit('progress', progress)
      console.log(`[Update] Download: ${progress.percent}%`)
    })

    autoUpdater.on('update-downloaded', (info) => {
      console.log('[Update] Downloaded:', info.version)
      this.emit('status', 'downloaded', info)
      // Prompt to install
      this.promptInstall(info)
    })

    autoUpdater.on('error', (error) => {
      console.error('[Update] Error:', error.message)
      this.emit('error', error)
    })
  }

  private async promptUpdate(info: any) {
    const win = BrowserWindow.getFocusedWindow()
    if (!win) return

    const result = await dialog.showMessageBox(win, {
      type: 'info',
      title: '发现新版本',
      message: `新版本 ${info.version} 可用`,
      detail: `当前版本: ${app.getVersion()}\n\n更新内容:\n${info.releaseNotes || '无更新说明'}`,
      buttons: ['立即下载', '稍后提醒'],
      defaultId: 0,
      cancelId: 1,
    })

    if (result.response === 0) {
      console.log('[Update] User chose to download')
      await autoUpdater.downloadUpdate()
    }
  }

  private async promptInstall(info: any) {
    const win = BrowserWindow.getFocusedWindow()
    if (!win) return

    const result = await dialog.showMessageBox(win, {
      type: 'info',
      title: '更新已就绪',
      message: `版本 ${info.version} 已下载完成`,
      detail: '是否立即重启应用以完成安装？',
      buttons: ['立即重启', '稍后'],
      defaultId: 0,
    })

    if (result.response === 0) {
      autoUpdater.quitAndInstall()
    }
  }

  async checkForUpdates(silent = false) {
    if (this.checking) return
    this.checking = true

    try {
      await autoUpdater.checkForUpdates()
    } catch (error: any) {
      if (!silent) {
        const win = BrowserWindow.getFocusedWindow()
        if (win) {
          await dialog.showMessageBox(win, {
            type: 'error',
            title: '更新检查失败',
            message: '无法检查更新',
            detail: error.message || '请检查网络连接',
          })
        }
      }
      this.emit('error', error)
    } finally {
      this.checking = false
    }
  }

  getProgress(): number {
    return this.downloadProgress
  }
}

// Global update manager instance
let updateManager: UpdateManager | null = null

export function getUpdateManager(): UpdateManager {
  if (!updateManager) {
    updateManager = new UpdateManager()
  }
  return updateManager
}
