import { useEffect, useRef, useState, type ReactNode } from 'react'
import {
  Check, ChevronDown, ChevronUp, CircleAlert, CircleCheck, CircleHelp, CircleX, Copy,
  FileImage, FileText, Info, ListChecks, LoaderCircle, Route, Sparkles, TerminalSquare,
  Trash2, X,
} from 'lucide-react'
import { Glyph } from './Canvas'
import { describe, entries, studio, title, example, conditionExample } from './model'
import type { Entry, Flow, LogEntry, Step } from './model'

export function Dialog({ heading, close, children }: { heading: string, close: () => void, children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = ref.current!
    dialog.showModal()
    return () => dialog.close()
  }, [])
  return <dialog ref={ref} aria-label={heading} onCancel={e => { e.preventDefault(); close() }}
    onMouseDown={e => { if (e.target === e.currentTarget) close() }}>
    <div className="sheet">
      <div className="section-head"><h2>{heading}</h2><button className="mini" aria-label="关闭" onClick={close}><X/></button></div>
      <div className="sheet-content">{children}</div>
    </div>
  </dialog>
}

const prompts = [
  '等待 2 秒，输入“周报”，按下 Ctrl+S',
  '点击 320,480，然后向下滚动 3 格',
  '重复 3 次：输入“完成”；按下回车',
  '如果出现文字“确认”：点击文字“确认”；否则等待 1 秒',
]

export function Generate({ append }: { append: (steps: Step[]) => void }) {
  const [prompt, change] = useState('')
  const [plan, show] = useState<Flow>()
  const [error, fail] = useState('')
  const [busy, pending] = useState(false)
  function edit(value: string) { change(value); show(undefined); fail('') }
  async function generate() {
    pending(true)
    fail('')
    try { show(await studio().generate(prompt.trim())) }
    catch (err) { fail(messageOf(err)) }
    finally { pending(false) }
  }
  return <div className="generate">
    <p>输入中文指令，在本地生成可编辑的步骤。检查后再添加到画布。</p>
    <textarea autoFocus rows={4} value={prompt} disabled={busy} onChange={e => edit(e.target.value)}
      aria-label="描述流程" maxLength={2000} placeholder={prompts[0]}/>
    {!plan && <>
      <h3>试试这些写法</h3>
      <div className="prompts">{prompts.map(text => <button key={text} disabled={busy} onClick={() => edit(text)}>{text}</button>)}</div>
    </>}
    {error && <p className="error">{error}</p>}
    {plan && <Review steps={plan.steps}/>}
    <div className="actions">
      {plan ? <button className="primary" onClick={() => append(plan.steps)}>添加到流程末尾</button>
        : <button className="primary" disabled={busy || !prompt.trim()} onClick={generate}><Sparkles/>{busy ? '正在生成…' : '生成步骤'}</button>}
    </div>
  </div>
}

export function Review({ steps }: { steps: Step[] }) {
  const list = entries(steps)
  return <div className="review">
    <h3>共 {list.length} 个步骤</h3>
    {list.map(({ step, depth, number, part }) => <div key={step.id} style={{ paddingLeft: depth * 18 }}>
      <span>{number}</span><Glyph type={step.type} size={15}/>
      <strong>{part === 'then' ? '满足 · ' : part === 'else' ? '否则 · ' : ''}{title(step)}</strong>
      <small>{describe(step)}</small>
    </div>)}
  </div>
}

export function Examples({ load, legacy }: { load: (flow: Flow) => void, legacy: () => void }) {
  return <div className="samples">
    <p>载入后可编辑，也可撤销返回原流程。点击「预览」只列出计划，不操作桌面。</p>
    <button onClick={() => load(example())}><ListChecks/><span><b>每日待办清单</b>真实运行前，请打开空白文本编辑器，在倒计时内切换过去。流程将写入标题和三行待办。</span></button>
    <button onClick={() => load(conditionExample())}><Route/><span><b>检查完成状态</b>用 OCR 分辨屏幕是否出现“已完成”，未出现则继续等待。需要文字识别支持。</span></button>
    <button onClick={legacy}><FileImage/><span><b>经典双图点击</b>从初版 ClickClickClick 载入 A、B 模板。请替换成目标窗口的截图后再运行。</span></button>
  </div>
}

export function Help() {
  return <div className="manual">
    <h3><FileText/>编排流程</h3>
    <p>点击动作会在选中步骤后插入。也可以把动作或已有步骤拖到连线上，放入循环、条件分支或移出分支。鼠标悬停连线可在任意位置插入。属性面板可上下移动、复制和禁用选中步骤。</p>
    <h3><CircleHelp/>预览和运行</h3>
    <p>预览只展示执行计划，会列出两个条件分支，循环体只展示一次。它不会点击、输入或识别屏幕。实际运行将控制桌面，倒计时内请切换到目标窗口，按 <kbd>F10</kbd> 紧急停止。</p>
    <p>最多 300 步、5 层嵌套，实际运行限 10 分钟和 5000 次操作。屏幕坐标为物理像素。识别时请保持缩放一致，模板尽量包含独特且稳定的局部。</p>
    <h3><CircleAlert/>录制与隐私</h3>
    <p>录制最长 120 秒。按 <kbd>F8</kbd> 结束并检查录制结果，按 <kbd>F10</kbd> 取消并丢弃。不会记录逐字输入的字母、数字或剪贴板内容。如需输入文字，请手动补充文本步骤。</p>
    <p>流程文件包含输入文本和图像模板。开启失败截图后，屏幕内容可能被保存在磁盘中。请避免暴露敏感信息，分享前检查文件。</p>
    <h3><Copy/>编辑快捷键</h3>
    <dl>
      {['Ctrl + O|打开', 'Ctrl + S|保存', 'Ctrl + Z|撤销', 'Ctrl + Y|重做', 'Ctrl + D|复制步骤', 'Delete|删除步骤', 'Alt + ↑ / ↓|上移或下移'].map(pair => {
        const [key, label] = pair.split('|')
        return <div key={key}><dt>{label}</dt><dd><kbd>{key}</kbd></dd></div>
      })}
    </dl>
  </div>
}

export const messageOf = (error: unknown) => error instanceof Error ?
  error.message.replace(/^Error invoking remote method '[^']+': (Error: )?/, '') : '操作未完成，请重试。'

export type Log = LogEntry & { time: string, number?: number }
const badges = { success: CircleCheck, warning: CircleAlert, info: Info, error: CircleX }
export function Ledger({ open, expand, logs, status, busy, clear, select, nodes }: {
  open: boolean, expand: (show: boolean) => void, logs: Log[], busy: boolean,
  status: string, clear: () => void, select: (id: string) => void, nodes: Map<string, Entry>
}) {
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (open && box.current) box.current.scrollTop = box.current.scrollHeight
  }, [open, logs])
  return <section className={'ledger' + (open ? ' expanded' : '')}>
    <div className="ledger-head">
      <button className="history-toggle" onClick={() => expand(!open)} aria-expanded={open}>
        <TerminalSquare size={17}/>执行记录 {!!logs.length && <span className="total">{logs.length}</span>}
        {open ? <ChevronDown size={15}/> : <ChevronUp size={15}/>}
      </button>
      <span className="status">{busy ? <LoaderCircle className="spin" size={14}/> :
        logs.at(-1)?.level === 'error' ? <CircleAlert className="problem" size={14}/> : <Check size={14}/>}{status}</span>
      <button className="mini" title="清空记录" disabled={!logs.length || busy} onClick={clear}><Trash2/></button>
    </div>
    {open && <div className="messages" ref={box} role="log" aria-label="执行记录">
      {!logs.length && <div className="log-empty">预览或运行流程后，在这里查看每一步的状态。</div>}
      {logs.map((line, i) => {
        const Badge = badges[line.level] || Info
        return <button className={'event ' + line.level} key={i} disabled={!nodes.has(line.id)} onClick={() => select(line.id)}>
          <time>{line.time}</time><Badge size={14}/><span>{line.number ? '第 ' + line.number + ' 步' : '流程'}</span>
          <span>{line.message}</span>
        </button>
      })}
    </div>}
  </section>
}
