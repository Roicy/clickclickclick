import { useEffect, useEffectEvent, useMemo, useRef, useState } from 'react'
import {
  BookOpen, Check, Circle, FilePlus2, FolderOpen, Play, Plus,
  Redo2, Route, Save, Square, StepForward, Undo2, X, ZoomIn, ZoomOut, TriangleAlert,
} from 'lucide-react'
import cursor from './cursor.svg'
import { FlowCanvas, Library } from './Canvas'
import { Inspector } from './Inspector'
import { Dialog, Examples, Generate, Help, Ledger, messageOf, Review } from './Panels'
import type { Log } from './Panels'
import { checkSize, copySteps, create, entries, example, insert, move, replaceStep, studio } from './model'
import type { Entry, Flow, Kind, LogEntry, Slot, Step, StudioEvent } from './model'

type Modal = 'samples' | 'generate' | 'insert' | 'help' | 'recording'
type Activity = 'dialog' | 'record' | 'preview' | 'run'
type Snapshot = { flow: Flow, selected: string }
const headings: Record<Modal, string> = {
  samples: '示例流程', generate: '中文生成流程', insert: '插入动作', help: '使用手册',
  recording: '检查录制结果',
}
const rootEnd = (flow: Flow): Slot => ({ parent: null, part: 'steps', index: flow.steps.length })
const initial = example()
const maxHistory = 60

export default function App() {
  const [snapshot, show] = useState<Snapshot>({ flow: initial, selected: initial.steps[1].id })
  const { flow, selected } = snapshot
  const [saved, markSaved] = useState(initial)
  const [past, setPast] = useState<Snapshot[]>([])
  const [future, setFuture] = useState<Snapshot[]>([])
  const [zoom, setZoom] = useState(100)
  const [modal, open] = useState<Modal>()
  const [slot, pointTo] = useState<Slot>(rootEnd(initial))
  const [busy, setBusy] = useState<Activity>()
  const [captureFailure, setCapture] = useState(false)
  const [logs, setLogs] = useState<Log[]>([])
  const [expanded, expand] = useState(false)
  const [status, setStatus] = useState('就绪')
  const [recorded, setRecording] = useState<Step[]>([])
  const [toast, notice] = useState<{ text: string, error: boolean }>()
  const [current, active] = useState('')
  const [results, setResults] = useState(new Map<string, LogEntry['level']>())
  const editGroup = useRef({ key: '', at: 0 })
  const lock = useRef(false)
  const dirty = saved !== flow
  const nodes = useMemo(() => new Map(entries(flow.steps).map(node => [node.step.id, node])), [flow.steps])
  const selectedNode = nodes.get(selected)
  const running = busy && busy !== 'dialog'

  useEffect(() => {
    if (!dirty && !running) return
    const block = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = true }
    window.addEventListener('beforeunload', block)
    return () => window.removeEventListener('beforeunload', block)
  }, [dirty, running])
  useEffect(() => {
    if (!toast) return
    const timer = setTimeout(() => notice(undefined), 4200)
    return () => clearTimeout(timer)
  }, [toast])

  function tell(text: string, error = false) { notice({ text, error }) }
  function log(line: LogEntry, finalResult = false) {
    const number = nodes.get(line.id)?.number
    const time = new Date().toLocaleTimeString('zh-CN', { hour12: false })
    setLogs(list => {
      // The engine logs a terminal event before returning. A cancelled countdown
      // can return a status directly, without ever starting the engine.
      const last = list.at(-1)
      if (finalResult && last?.level === line.level && last.message.replace(/^【模拟】/, '') === line.message) return list
      return [...list.slice(-999), { ...line, number, time }]
    })
    if (line.id) {
      active(line.id)
      setResults(previous => new Map(previous).set(line.id, line.level))
    }
  }
  const onEvent = useEffectEvent((event: StudioEvent) => {
    if (event.type === 'status') setStatus(event.message)
    else log(event)
  })
  useEffect(() => window.studio?.onEvent(event => onEvent(event)), [])

  function reveal(id: string) {
    requestAnimationFrame(() => document.getElementById('node-' + id)?.scrollIntoView({ block: 'nearest', inline: 'nearest' }))
  }
  function select(id: string) {
    editGroup.current.key = ''
    show({ flow, selected: id })
  }
  function resetResults() { setResults(new Map()); active(''); setStatus('就绪') }
  function commit(next: Flow, id: string, group = '') {
    if (next === flow) return
    try { checkSize(next.steps) } catch (e) { tell(messageOf(e), true); return }
    const now = Date.now()
    if (!group || group !== editGroup.current.key || now - editGroup.current.at > 850) {
      setPast(previous => [...previous.slice(1 - maxHistory), snapshot])
    }
    editGroup.current = { key: group, at: now }
    setFuture([])
    resetResults()
    show({ flow: next, selected: id })
    if (!group) reveal(id)
  }
  function go(back: boolean) {
    const next = (back ? past : future).at(-1)
    if (!next) return
    editGroup.current.key = ''
    if (back) { setPast(past.slice(0, -1)); setFuture([...future, snapshot]) }
    else { setPast([...past, snapshot]); setFuture(future.slice(0, -1)) }
    resetResults()
    show(next)
    reveal(next.selected)
  }
  function load(next: Flow, savedFile = false) {
    checkSize(next.steps)
    open(undefined)
    commit(next, next.steps[0]?.id || '')
    if (savedFile || !next.steps.length) markSaved(next)
    setLogs([])
    expand(false)
    setZoom(100)
    requestAnimationFrame(() => document.querySelector('.workspace')?.scrollTo(0, 0))
  }
  function fresh() { load({ version: 2, name: '未命名流程', steps: [] }) }
  function patch(node: Entry, change: Partial<Step>) {
    const updated = { ...node.step, ...change }
    for (const k of Object.keys(change) as (keyof Step)[]) {
      if (updated[k] === undefined) delete updated[k]
    }
    const steps = replaceStep(flow.steps, node, updated)
    const key = Object.keys(change)[0]
    commit({ ...flow, steps }, updated.id, ['text', 'x', 'y', 'ms', 'amount', 'count', 'timeout', 'threshold', 'keys', 'label'].includes(key) ?
      node.step.id + '-' + key : '')
  }
  function addSteps(items: Step[], at: Slot) {
    const steps = insert(flow.steps, at, items)
    checkSize(steps)
    open(undefined)
    commit({ ...flow, steps }, items[0].id)
  }
  function append(items: Step[]) {
    try { addSteps(copySteps(items), rootEnd(flow)) }
    catch (err) { open(undefined); tell(messageOf(err), true) }
  }
  function add(type: Kind, at?: Slot) {
    const where = at || (selectedNode ? { ...selectedNode, index: selectedNode.index + 1 } : rootEnd(flow))
    try { addSteps([create(type)], where) }
    catch (err) { open(undefined); tell(messageOf(err), true) }
  }
  function duplicate(node: Entry) {
    try { addSteps(copySteps([node.step]), { ...node, index: node.index + 1 }) }
    catch (err) { tell(messageOf(err), true) }
  }
  function remove(node: Entry) {
    const steps = replaceStep(flow.steps, node)
    const list = entries(steps)
    commit({ ...flow, steps }, list[Math.min(node.number - 1, list.length - 1)]?.step.id || '')
  }
  function relocate(node: Entry, at: Slot) {
    try {
      const steps = move(flow.steps, node, at)
      if (steps !== flow.steps) commit({ ...flow, steps }, node.step.id)
    } catch (err) { tell(messageOf(err), true) }
  }
  function offset(node: Entry, by: number) {
    if (node.index + by < 0 || node.index + by >= node.length) return
    relocate(node, { ...node, index: node.index + (by > 0 ? 2 : -1) })
  }

  async function interact(work: () => Promise<void>, mode: Activity = 'dialog') {
    if (lock.current) return
    lock.current = true
    setBusy(mode)
    notice(undefined)
    try { await work() }
    catch (err) {
      if (mode !== 'dialog') {
        setStatus('操作失败')
        log({ id: '', message: messageOf(err), level: 'error' })
        expand(true)
      }
      tell(messageOf(err), true)
    } finally {
      setBusy(undefined)
      active('')
      lock.current = false
    }
  }
  function browse() {
    interact(async () => {
      const next = await studio().open()
      if (next) load(next, true)
    })
  }
  function save() {
    interact(async () => {
      if (await studio().save(flow)) {
        markSaved(flow)
        editGroup.current.key = ''
        tell('流程已保存')
      }
    })
  }
  function legacy() {
    open(undefined)
    interact(async () => load(await studio().legacy()))
  }
  function record() {
    open(undefined)
    interact(async () => {
      setStatus('等待录制')
      const items = await studio().record()
      setStatus(items ? '录制结束' : '已取消')
      if (!items?.length) { if (items) tell('未录制到可添加的步骤'); return }
      setRecording(items)
      open('recording')
    }, 'record')
  }
  function run(preview: boolean) {
    interact(async () => {
      const api = studio()
      setResults(new Map())
      setLogs([])
      expand(true)
      setStatus(preview ? '正在预览' : '等待确认')
      log({ id: '', message: preview ? '预览计划，不实际操作桌面。循环体展示一次，条件的两个分支均会列出。' : '准备运行', level: 'info' })
      const result = await api.run(flow, { preview, captureFailure: !preview && captureFailure })
      if (!result) { setStatus('已取消'); log({ id: '', level: 'info', message: '已取消' }); return }
      const { status, message } = result
      const finished = status === 'completed'
      setStatus(finished ? (preview ? '预览完成' : '运行完成') : status === 'stopped' ? '已停止' : '运行失败')
      log({ id: '', message, level: finished ? 'success' : status === 'stopped' ? 'warning' : 'error' }, true)
    }, preview ? 'preview' : 'run')
  }

  const handleKey = useEffectEvent((event: KeyboardEvent) => {
    if (modal || busy || event.isComposing || event.defaultPrevented) return
    const key = event.key.toLowerCase()
    const editing = event.target instanceof HTMLElement && !!event.target.closest('input,textarea,select,[contenteditable=true]')
    if (event.ctrlKey && key === 's') { event.preventDefault(); save() }
    else if (event.ctrlKey && key === 'o') { event.preventDefault(); browse() }
    else if (editing) return
    else if (event.ctrlKey && (key === 'z' || key === 'y')) { event.preventDefault(); go(key === 'z' && !event.shiftKey) }
    else if (selectedNode && event.ctrlKey && key === 'd') { event.preventDefault(); duplicate(selectedNode) }
    else if (selectedNode && key === 'delete') { event.preventDefault(); remove(selectedNode) }
    else if (selectedNode && event.altKey && ['arrowup', 'arrowdown'].includes(key)) {
      event.preventDefault()
      offset(selectedNode, key === 'arrowup' ? -1 : 1)
    } else if (key === 'f1') { event.preventDefault(); open('help') }
  })
  useEffect(() => {
    const listener = (event: KeyboardEvent) => handleKey(event)
    window.addEventListener('keydown', listener)
    return () => window.removeEventListener('keydown', listener)
  }, [])

  return <div className="studio">
    <header>
      <div className="logo"><img src={cursor} alt=""/><b>ClickClickClick</b><small>2.0</small></div>
      <div className="filename" title={dirty ? '尚未保存' : '点击编辑流程名称'}>
        <input aria-label="流程名称" placeholder="未命名流程" maxLength={80} disabled={!!busy} value={flow.name}
          onFocus={e => e.target.select()} onChange={e => commit({ ...flow, name: e.target.value }, selected, 'name')}
          onKeyDown={e => { if (e.key === 'Enter') e.currentTarget.blur() }}/>
        {dirty && <i/>}
      </div>
      <div className="icons" inert={!!busy}>
        <button title="新建流程" aria-label="新建流程" onClick={fresh}><FilePlus2/></button>
        <button title="打开流程  Ctrl+O" aria-label="打开流程" onClick={browse}><FolderOpen/></button>
        <button title="保存流程  Ctrl+S" aria-label="保存流程" onClick={save}><Save/></button>
        <span/>
        <button disabled={!past.length} title="撤销  Ctrl+Z" aria-label="撤销" onClick={() => go(true)}><Undo2/></button>
        <button disabled={!future.length} title="重做  Ctrl+Y" aria-label="重做" onClick={() => go(false)}><Redo2/></button>
      </div>
      <div className="execution">
        {running ? <>
          <span className="running-hint">{busy === 'record' ? 'F8 保留，F10 取消' : busy === 'preview' ? '正在预览' : 'F10 急停'}</span>
          <button className="stop" onClick={() => studio().stop().catch(e => tell(messageOf(e), true))}><Square fill="currentColor"/>停止</button>
        </> : <>
          <button className="record" disabled={!!busy} onClick={record}><Circle fill="currentColor"/>录制</button>
          <button className="preview" title="只预览计划，不操作桌面" disabled={!!busy || !nodes.size} onClick={() => run(true)}><StepForward/>预览</button>
          <button className="start-run" title="确认后在桌面真实运行" disabled={!!busy || !nodes.size} onClick={() => run(false)}><Play fill="currentColor"/>运行</button>
        </>}
      </div>
    </header>
    <main inert={!!busy}>
      <aside className="library">
        <Library add={add} generate={() => open('generate')}/>
      </aside>
      <section className="canvas">
        <div className="section-head">
          <h2>流程编排</h2><span className="total">{nodes.size} 步</span>
          <div className="canvas-tools">
            <button onClick={() => open('samples')}><Route/>示例流程</button>
            <button title="使用手册  F1" onClick={() => open('help')}><BookOpen/>帮助</button>
          </div>
        </div>
        <div className="workspace">
          <div className="paper" style={{ zoom: zoom / 100 }}>
            <FlowCanvas steps={flow.steps} nodes={nodes} selected={selected} results={results} current={current}
              select={select} duplicate={duplicate} remove={remove} toggle={item => patch(item, { enabled: item.step.enabled === false })}
              drop={(payload, at) => 'kind' in payload ? add(payload.kind, at) : relocate(nodes.get(payload.id)!, at)}
              insertAt={at => { pointTo(at); open('insert') }}/>
          </div>
          {!nodes.size && <div className="empty-guide">
            <h2>添加第一个动作</h2>
            <p>从左侧拖入动作，或直接描述想完成的操作。</p>
            <button className="outline" onClick={() => open('generate')}><Plus/>中文生成流程</button>
          </div>}
        </div>
        <div className="zoom">
          <button title="缩小" className="mini" disabled={zoom <= 60} onClick={() => setZoom(zoom - 10)}><ZoomOut/></button>
          <button title="还原缩放" className="zoom-value" onClick={() => setZoom(100)}>{zoom}%</button>
          <button title="放大" className="mini" disabled={zoom >= 140} onClick={() => setZoom(zoom + 10)}><ZoomIn/></button>
        </div>
      </section>
      <Inspector node={selectedNode} update={change => { if (selectedNode) patch(selectedNode, change) }}
        duplicate={duplicate} remove={remove} offset={offset} interact={interact}
        captureFailure={captureFailure} setCapture={v => {
          setCapture(v)
          if (v) tell('实际运行失败时将保存屏幕截图，请留意屏幕上的隐私信息。')
        }} failures={() => interact(() => studio().openFailures())}/>
    </main>
    <Ledger logs={logs} status={status} open={expanded} expand={expand} busy={!!running}
      clear={() => { setLogs([]); resetResults() }} nodes={nodes} select={id => { select(id); reveal(id) }}/>
    {modal && <Dialog heading={headings[modal]} close={() => { open(undefined); setRecording([]) }}>
      {modal === 'insert' && <Library picking add={kind => add(kind, slot)}/>}
      {modal === 'generate' && <Generate append={append}/>}
      {modal === 'samples' && <Examples load={load} legacy={legacy}/>}
      {modal === 'help' && <Help/>}
      {modal === 'recording' && <>
        <Review steps={recorded}/>
        <div className="actions"><button onClick={() => { open(undefined); setRecording([]) }}>放弃录制</button>
          <button className="primary" onClick={() => { append(recorded); setRecording([]) }}>添加到流程末尾</button></div>
      </>}
    </Dialog>}
    {toast && <div className="toast" role="status">{toast.error ? <TriangleAlert/> : <Check/>}{toast.text}
      <button aria-label="关闭提示" onClick={() => notice(undefined)}><X size={16}/></button></div>}
  </div>
}
