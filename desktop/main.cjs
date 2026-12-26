'use strict'
const { app, BrowserWindow, dialog, globalShortcut, ipcMain, screen, session, shell } = require('electron')
const fs = require('node:fs/promises')
const path = require('node:path')
const createRunner = require('./runner.cjs')

app.setName('ClickClickClick')
const failures = path.join(app.getPath('userData'), 'Failures')
const delay = ms => new Promise(resolve => setTimeout(resolve, ms))
const live = win => win && !win.isDestroyed()
const runner = createRunner(app, failures, sendEvent)
let editor, task, bar, picker
const panels = new Map()
const shortcuts = new Set()

function sendEvent(event) {
  if (live(editor)) editor.webContents.send('activity', event)
  if (live(bar) && event.type === 'status') bar.webContents.send('panel-state', event.message)
}

function windowFor(options, preload = 'panel-preload.cjs') {
  const win = new BrowserWindow({
    show: false, autoHideMenuBar: true, ...options,
    webPreferences: { sandbox: true, contextIsolation: true, nodeIntegration: false,
      webviewTag: false, devTools: !app.isPackaged, preload: path.join(__dirname, preload) },
  })
  win.removeMenu()
  win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
  win.webContents.on('will-navigate', event => event.preventDefault())
  win.webContents.on('will-attach-webview', event => event.preventDefault())
  win.webContents.on('before-input-event', (event, input) => {
    if (input.key === 'F5' || (input.control && input.key.toLowerCase() === 'r')) event.preventDefault()
  })
  return win
}

function register(key) {
  if (shortcuts.has(key)) return
  if (!globalShortcut.register(key, () => {
    if (task?.command === 'record' && key === 'F10') task.discard = true
    stop()
  })) throw new Error(key + ' 已被占用。请释放快捷键再试')
  shortcuts.add(key)
}

function stop() {
  if (!task || task.stopped) return
  task.stopped = true
  picker?.(null)
  runner.stop()
  sendEvent({ type: 'status', message: '正在停止…' })
}

function cleanup() {
  for (const key of shortcuts) globalShortcut.unregister(key)
  shortcuts.clear()
  picker = null
  const windows = [...panels.keys(), bar]
  panels.clear()
  bar = null
  for (const win of windows) if (live(win)) win.destroy()
  if (live(editor) && task?.hidden) {
    if (editor.isMinimized()) editor.restore()
    editor.show()
    editor.focus()
  }
}

function hideEditor() {
  task.hidden = true
  editor.hide()
}

async function showBar(mode) {
  register('F10')
  if (mode === 'record') register('F8')
  const { x, y, width } = screen.getPrimaryDisplay().workArea
  hideEditor()
  const win = bar = windowFor({ width: 384, height: 56, x: x + Math.round(width / 2) - 192, y: y + 12,
    frame: false, resizable: false, minimizable: false, maximizable: false, alwaysOnTop: true,
    skipTaskbar: true, focusable: false, backgroundColor: '#19233d' })
  win.setContentProtection(true)
  win.setAlwaysOnTop(true, 'screen-saver')
  win.on('closed', () => { if (bar === win) stop() })
  win.webContents.on('render-process-gone', stop)
  await win.loadFile(path.join(__dirname, 'panel.html'), { hash: mode })
  if (!live(win) || task.stopped) return
  win.showInactive()
  for (let i = 3; i > 0 && !task.stopped; i--) {
    sendEvent({ type: 'status', message: i + ' 秒后开始' + (mode === 'record' ? '录制' : '运行') + ' · F10 取消' })
    for (let j = 0; j < 10 && !task.stopped; j++) await delay(100)
  }
  if (!live(win) || !win.isVisible()) stop()
}

async function confirm(mode, captureFailure) {
  const recording = mode === 'record'
  const detail = recording
    ? '只记录鼠标单击、滚轮与支持的功能键和快捷键，最长 120 秒。不会记录输入的字母、数字或剪贴板。按 F8 结束并保留，按 F10 取消。'
    : '将向当前前台窗口发送点击和按键。请先核对所有步骤，关闭敏感窗口，并在 3 秒倒计时内切换到目标。按 F10 可随时停止。'
      + (captureFailure ? '\n已启用失败截图，出错时会在本机保存整个桌面的图像。' : '')
  const result = await dialog.showMessageBox(editor, {
    type: 'warning', title: 'ClickClickClick', message: recording ? '开始录制桌面操作？' : '允许此流程操作桌面？',
    detail, buttons: ['取消', recording ? '开始录制' : '确认运行'], cancelId: 0, defaultId: 0, noLink: true,
  })
  return result.response === 1 && !task.stopped
}

async function run(flow, options) {
  if (typeof options?.preview !== 'boolean') throw new Error('请选择运行模式')
  if (options.preview) return runner.send('run', { flow, preview: true })
  const checked = await runner.send('validate', { flow })
  const captureFailure = options.captureFailure === true
  if (task.stopped || !await confirm('run', captureFailure)) return null
  await showBar('run')
  if (task.stopped) return { status: 'stopped', message: '已取消运行' }
  sendEvent({ type: 'status', message: '正在运行 · F10 急停' })
  return runner.send('run', { flow: checked, preview: false, captureFailure })
}

async function record() {
  if (!await confirm('record')) return null
  await showBar('record')
  if (task.stopped) return null
  const hwnd = bar.getNativeWindowHandle()
  const indicator = hwnd.length === 8 ? Number(hwnd.readBigUInt64LE()) : hwnd.readUInt32LE()
  sendEvent({ type: 'status', message: '录制中 · F10 取消' })
  const steps = await runner.send('record', { indicator })
  return task.discard ? null : steps
}

ipcMain.on('panel-finish', (event, coords) => {
  const win = BrowserWindow.fromWebContents(event.sender)
  if (!win || event.senderFrame !== event.sender.mainFrame) return
  if (win === bar || (panels.has(win) && !coords)) return stop()
  const rect = panels.get(win)
  if (!picker || !rect || !Array.isArray(coords) || coords.length !== 4 ||
      !coords.every((n, i) => Number.isInteger(n) && n >= 0 && n < (i % 2 ? rect.height : rect.width))) return
  const convert = (x, y) => screen.dipToScreenPoint({ x: rect.x + x, y: rect.y + y })
  picker([convert(coords[0], coords[1]), convert(coords[2], coords[3])])
})

async function selectScreen(mode) {
  register('Escape')
  hideEditor()
  const choice = new Promise(resolve => { picker = resolve })
  await Promise.all(screen.getAllDisplays().map(async display => {
    const win = windowFor({ ...display.bounds, transparent: true, frame: false, hasShadow: false,
      resizable: false, skipTaskbar: true, alwaysOnTop: true, enableLargerThanScreen: true })
    panels.set(win, display.bounds)
    win.setAlwaysOnTop(true, 'screen-saver')
    win.on('closed', () => { if (panels.has(win)) stop() })
    win.webContents.on('render-process-gone', stop)
    await win.loadFile(path.join(__dirname, 'panel.html'), { hash: mode })
    if (!task.stopped) { win.setBounds(display.bounds); win.show() }
  }))
  const points = await choice
  if (!points || task.stopped) return null
  const [a, b] = points
  if (mode === 'point') return a
  for (const win of panels.keys()) if (live(win)) win.hide()
  await delay(250)
  if (task.stopped) return null
  try {
    const image = await runner.send('capture', { region: [Math.min(a.x, b.x), Math.min(a.y, b.y),
      Math.abs(a.x - b.x), Math.abs(a.y - b.y)] })
    return task.stopped ? null : image
  } catch (error) {
    if (task.stopped) return null
    throw error
  }
}

async function openFile(image) {
  const extension = image ? 'png' : 'json'
  const selected = await dialog.showOpenDialog(editor, { properties: ['openFile'],
    filters: [{ name: image ? 'PNG 图像' : 'ClickClickClick 流程', extensions: [extension] }] })
  if (selected.canceled) return null
  const file = selected.filePaths[0]
  if (path.extname(file).toLowerCase() !== '.' + extension) throw new Error('文件扩展名不正确')
  const stats = await fs.stat(file)
  if (!stats.isFile() || stats.size > (image ? 8 : 40) * 1024 * 1024) throw new Error('文件过大或格式不正确')
  if (image) {
    const data = 'data:image/png;base64,' + (await fs.readFile(file)).toString('base64')
    await runner.send('validate', { flow: { version: 2, name: 'PNG', steps: [{ id: '1', type: 'image', image: data }] } })
    return data
  }
  let flow
  try { flow = JSON.parse((await fs.readFile(file, 'utf8')).replace(/^\uFEFF/, '')) }
  catch { throw new Error('无法读取流程，请选择 UTF-8 JSON 文件') }
  return runner.send('validate', { flow })
}

async function save(flow) {
  const checked = await runner.send('validate', { flow })
  const result = await dialog.showSaveDialog(editor, {
    defaultPath: path.join(app.getPath('documents'), checked.name.replace(/[<>:"/\\|?*]/g, '_') + '.ccc.json'),
    filters: [{ name: 'ClickClickClick 流程', extensions: ['json'] }],
  })
  if (result.canceled) return null
  if (path.extname(result.filePath).toLowerCase() !== '.json') throw new Error('请保存为 .json 文件')
  await fs.writeFile(result.filePath, JSON.stringify(checked, null, 2) + '\n', 'utf8')
  return result.filePath
}

const api = new Map(Object.entries({
  open: () => openFile(false), image: () => openFile(true), save, run, record,
  point: () => selectScreen('point'), capture: () => selectScreen('capture'),
  generate: prompt => runner.send('generate', { prompt }), legacy: () => runner.send('legacy'),
  openFailures: async () => {
    await fs.mkdir(failures, { recursive: true })
    if (await shell.openPath(failures)) throw new Error('无法打开失败截图目录')
  },
}))

ipcMain.handle('studio', async (event, command, ...args) => {
  if (!live(editor) || event.sender !== editor.webContents || event.senderFrame !== editor.webContents.mainFrame)
    return { error: '无效请求' }
  if (command === 'stop') { stop(); return {} }
  if (task || !api.has(command)) return { error: '请先结束当前操作' }
  task = { command, stopped: false }
  try { return { result: await api.get(command)(...args) } }
  catch (error) { return { error: error.message || '操作失败' } }
  finally { cleanup(); task = null }
})

async function init() {
  session.defaultSession.setPermissionRequestHandler((_, __, callback) => callback(false))
  session.defaultSession.setPermissionCheckHandler(() => false)
  session.defaultSession.webRequest.onBeforeRequest({ urls: ['http://*/*', 'https://*/*', 'ws://*/*', 'wss://*/*'] },
    (_, callback) => callback({ cancel: true }))
  const win = editor = windowFor({ width: 1440, height: 930, minWidth: 1100, minHeight: 720,
    backgroundColor: '#f6f7fb', title: 'ClickClickClick 2.0' }, 'preload.cjs')
  win.webContents.on('will-prevent-unload', event => {
    const choice = dialog.showMessageBoxSync(win, { type: 'question', message: '流程尚未保存，要放弃修改吗？',
      buttons: ['继续编辑', '放弃并关闭'], cancelId: 0, defaultId: 0 })
    if (choice === 1) event.preventDefault()
  })
  win.webContents.on('render-process-gone', () => { stop(); win.destroy() })
  win.on('closed', () => { stop(); cleanup(); runner.shutdown(); app.quit() })
  await win.loadFile(path.join(__dirname, '..', 'web', ...(app.isPackaged ? [] : ['dist']), 'index.html'))
  win.show()
}

if (!app.requestSingleInstanceLock()) app.quit()
else {
  app.on('second-instance', () => {
    if (!live(editor) || task?.hidden) return
    editor.restore()
    editor.show()
    editor.focus()
  })
  app.on('will-quit', () => { globalShortcut.unregisterAll(); runner.shutdown() })
  app.whenReady().then(init).catch(() => {
    dialog.showErrorBox('ClickClickClick', '界面加载失败。请解压完整的发布包，或先构建编辑器')
    app.quit()
  })
}
