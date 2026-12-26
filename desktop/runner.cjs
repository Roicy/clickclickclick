'use strict'
const { spawn } = require('node:child_process')
const { createInterface } = require('node:readline')
const path = require('node:path')

// One resident child, one in-flight request. Its stdin remains available for stop.
module.exports = function createRunner(app, failureDir, onEvent) {
  const dev = path.join(__dirname, '..')
  let worker, request, closing, sequence = 0

  function settle(error, value) {
    if (!request) return
    const job = request
    request = null
    clearTimeout(job.timer)
    clearTimeout(job.abortTimer)
    if (error) job.reject(error)
    else job.resolve(value)
  }

  function shutdown(reason = '执行器已关闭') {
    if (!worker || closing) return
    closing = reason
    worker.kill()
  }

  function start() {
    const exe = app.isPackaged ? path.join(process.resourcesPath, 'runner', 'ClickRunner.exe')
      : path.join(dev, '.venv', 'Scripts', 'python.exe')
    const child = spawn(exe, app.isPackaged ? [] : [path.join(dev, 'main.py')], {
      windowsHide: true, stdio: ['pipe', 'pipe', 'ignore'],
      cwd: app.isPackaged ? path.dirname(exe) : dev,
      env: { ...process.env, CCC_FAILURES: failureDir, PYTHONUTF8: '1', PYTHONNOUSERSITE: '1' },
    })
    worker = child
    const failed = () => {
      if (worker === child) shutdown('本地执行器已断开。请检查应用是否解压完整')
    }
    child.on('error', failed)
    child.stdin.on('error', failed)
    child.once('close', () => {
      if (worker !== child) return
      const reason = closing || '本地执行器意外退出'
      worker = closing = null
      settle(new Error(reason))
    })
    createInterface({ input: child.stdout, crlfDelay: Infinity }).on('line', line => {
      if (worker !== child || closing || !request) return
      let data
      try { data = JSON.parse(line) } catch { return failed() }
      if (data.id !== request.id) return
      if (data.event) onEvent(data.event)
      else settle(data.error ? new Error(data.error) : null, data.result)
    })
  }

  function send(command, fields = {}) {
    if (request || closing) throw new Error('请先结束当前操作')
    const id = ++sequence
    const message = JSON.stringify({ ...fields, id, command }) + '\n'
    if (Buffer.byteLength(message) > 40 * 1024 * 1024) throw new Error('请求超过 40 MiB')
    if (!worker) start()
    return new Promise((resolve, reject) => {
      const seconds = command === 'run' ? 615 : command === 'record' ? 130 : 30
      const timer = setTimeout(() => shutdown('执行器响应超时，已停止'), seconds * 1000)
      request = { id, resolve, reject, timer }
      worker.stdin.write(message)
    })
  }

  function stop() {
    if (!worker || !request || request.abortTimer) return
    worker.stdin.write(JSON.stringify({ command: 'stop', id: request.id }) + '\n')
    request.abortTimer = setTimeout(() => shutdown('执行器未及时响应，已强制停止'), 3000)
  }
  return { send, stop, shutdown }
}
