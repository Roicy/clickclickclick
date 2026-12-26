'use strict'
const mode = location.hash.slice(1)
const $ = selector => document.querySelector(selector)
const closePanel = () => window.panel.finish(null)
document.addEventListener('keydown', event => { if (event.key === 'Escape') closePanel() })
document.addEventListener('contextmenu', closePanel)
if (mode === 'record' || mode === 'run') {
  $('#bar').hidden = false
  $('#bar').className = mode
  $('button').addEventListener('click', closePanel)
  if (mode === 'record') $('button').textContent = '结束并保留 · F8'
  window.panel.listen(value => { $('#message').textContent = value })
} else {
  const mask = $('#mask')
  const box = $('#box')
  const point = mode === 'point'
  mask.hidden = false
  $('#help').textContent = (point ? '单击取点' : '拖动框选图像') + '    ·    Esc 取消'
  let start
  const coords = e => [Math.max(0, Math.min(innerWidth - 1, Math.round(e.clientX))),
                       Math.max(0, Math.min(innerHeight - 1, Math.round(e.clientY)))]
  mask.onpointerdown = e => {
    if (e.button !== 0) return
    mask.setPointerCapture(e.pointerId)
    start = coords(e)
  }
  mask.onpointermove = e => {
    if (!start || point) return
    const [x, y] = coords(e)
    box.hidden = false
    Object.assign(box.style, {
      left: Math.min(start[0], x) + 'px', top: Math.min(start[1], y) + 'px',
      width: Math.abs(start[0] - x) + 'px', height: Math.abs(start[1] - y) + 'px',
    })
  }
  mask.onpointerup = e => {
    if (!start || e.button !== 0) return
    const end = coords(e)
    if (point || (end[0] !== start[0] && end[1] !== start[1])) window.panel.finish([...start, ...end])
    start = null
    box.hidden = true
  }
}
