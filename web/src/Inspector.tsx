import { useState, type ReactNode } from 'react'
import {
  ArrowDown, ArrowUp, Copy, Crosshair, ImagePlus, Keyboard, Scan, Trash2,
} from 'lucide-react'
import { Glyph } from './Canvas'
import { palette, studio } from './model'
import type { Entry, Step } from './model'

function Field({ name, children, units }: { name: string, children: ReactNode, units?: string }) {
  return <label className="field">
    <span className="label">{name}{units && <small>{units}</small>}</span>
    {children}
  </label>
}

function IntInput({ value, save, min = -100000, max = 100000, suffix, noZero, name }: {
  value: number, save: (n: number) => void, min?: number, max?: number, suffix?: string, noZero?: boolean, name: string
}) {
  const [draft, set] = useState<string>()
  function allowed(text: string) {
    const n = Number(text)
    return /^-?\d+$/.test(text) && Number.isInteger(n) && n >= min && n <= max && (!noZero || n !== 0)
  }
  return <span className="number-input">
    <input value={draft ?? value} inputMode="numeric" aria-label={name}
      aria-invalid={draft !== undefined && !allowed(draft)} title={min + ' 至 ' + max + ' 的整数' + (noZero ? '，不含 0' : '')}
      onChange={e => {
        const next = e.target.value
        set(next)
        if (allowed(next)) save(Number(next))
      }}
      onBlur={() => set(undefined)}
      onKeyDown={e => {
        if (e.key === 'Enter') e.currentTarget.blur()
      }}/>
    {suffix && <em>{suffix}</em>}
  </span>
}

function Coordinates({ step, update, interact }: Pick<Props, 'update' | 'interact'> & { step: Step }) {
  return <div>
    <div className="split">
      <Field name="横坐标 X"><IntInput name="横坐标" value={step.x ?? 0} save={x => update({ x })}/></Field>
      <Field name="纵坐标 Y"><IntInput name="纵坐标" value={step.y ?? 0} save={y => update({ y })}/></Field>
    </div>
    <button className="outline full" onClick={() => interact(async () => {
      const point = await studio().point()
      if (point) update(point)
    })}><Crosshair/>屏幕取点</button>
  </div>
}

function ImageField({ step, update, interact }: Pick<Props, 'update' | 'interact'> & { step: Step }) {
  const similarity = Math.round((step.threshold ?? .85) * 100)
  function select(kind: 'image' | 'capture') {
    interact(async () => {
      const image = await studio()[kind]()
      if (image) update({ image })
    })
  }
  return <>
    <div>
      <span className="label">模板图像</span>
      <button className="thumbnail" onClick={() => select('capture')} title="框选新的模板">
        {step.image?.startsWith('data:image/png;base64,') ? <img src={step.image} alt="目标模板"/> : <><Scan size={24}/>在桌面框选一块区域</>}
      </button>
      <div className="split">
        <button className="outline" onClick={() => select('capture')}><Scan/>框选截图</button>
        <button className="outline" onClick={() => select('image')}><ImagePlus/>导入 PNG</button>
      </div>
    </div>
    <Field name="最低相似度" units={similarity + '%'}>
      <input type="range" min="50" max="100" value={similarity} onChange={e => update({ threshold: Number(e.target.value) / 100 })}/>
    </Field>
  </>
}

function KeyField({ step, update }: { step: Step, update: Props['update'] }) {
  const [listening, listen] = useState(false)
  return <>
    <Field name="按键或组合键">
      <div className="key-input">
        <input type="text" aria-label="按键或组合键" value={step.keys || ''} maxLength={40}
          placeholder="例如 ctrl+s" onChange={e => update({ keys: e.target.value.toLowerCase().replaceAll(' ', '') })}/>
        <button className="mini" title="按下组合键进行设置" aria-pressed={listening}
          onClick={event => { event.currentTarget.focus(); listen(!listening) }} onBlur={() => listen(false)}
          onKeyDown={event => {
            if (!listening) return
            event.preventDefault()
            event.stopPropagation()
            if (['Control', 'Alt', 'Shift', 'Meta'].includes(event.key) || event.metaKey) return
            const key = event.key === ' ' ? 'space' : event.key.toLowerCase().replace('arrow', '').replace('escape', 'esc')
            update({ keys: [event.ctrlKey && 'ctrl', event.altKey && 'alt', event.shiftKey && 'shift', key].filter(Boolean).join('+') })
            listen(false)
          }}><Keyboard/></button>
      </div>
    </Field>
    <p className="hint">{listening ? '请按下组合键，或点击空白取消。' : '可直接输入按键名称，或点键盘图标后按键。F8、F9、F10、F12 已保留。'}</p>
  </>
}

interface Props {
  node?: Entry
  update: (change: Partial<Step>) => void
  duplicate: (node: Entry) => void
  remove: (node: Entry) => void
  offset: (node: Entry, by: number) => void
  interact: (work: () => Promise<void>) => void
  captureFailure: boolean
  setCapture: (enabled: boolean) => void
  failures: () => void
}
const notes = {
  click: '坐标使用物理像素，副屏坐标可以为负数。运行前确认目标窗口位置。',
  scroll: '正数向上，负数向下。未指定位置时使用当前鼠标位置。',
  text: '文本会写入当前焦点所在的输入框。请先点击指定输入框或切换到目标窗口。',
  hotkey: '',
  wait: '先等待指定时长，再执行下一步。适合给窗口切换和页面加载留出时间。',
  image: '识别屏幕中与模板相似的区域。超时未找到时，流程会报错并停止。',
  ocr: '通过 OCR 查找屏幕文字。超时未找到时，流程会报错并停止。',
  repeat: '把要重复的动作拖入循环体。外层步骤会在全部循环结束后继续执行。',
  if: '只检测一次，不触发点击。把不同动作拖入满足条件和否则分支。',
}
export function Inspector({ node, update, duplicate, remove, offset, interact, captureFailure, setCapture, failures }: Props) {
  const s = node?.step
  return <aside className="inspector">
    <div className="section-head"><h2>步骤属性</h2>{node && <small>第 {node.number} 步</small>}</div>
    <div className="settings" key={s?.id}>
      {s && node ? <>
        <div className="chosen">
          <Glyph type={s.type}/><strong>{palette[s.type].name}</strong>
          <button className="switch" role="switch" aria-checked={s.enabled !== false} onClick={() => update({ enabled: s.enabled === false })}>
            {s.enabled === false ? '已禁用' : '已启用'}<i/>
          </button>
        </div>
        <Field name="步骤名称" units="选填">
          <input aria-label="步骤名称" value={s.label || ''} placeholder={palette[s.type].name} maxLength={80}
            onChange={e => update({ label: e.target.value || undefined })}/>
        </Field>
        {s.type === 'click' && <>
          <Field name="点击方式">
            <select value={s.button ?? 'left'} onChange={e => update({ button: e.target.value as Step['button'] })}>
              <option value="left">左键单击</option><option value="double">左键双击</option><option value="right">右键单击</option>
            </select>
          </Field>
          <Coordinates step={s} update={update} interact={interact}/>
        </>}
        {s.type === 'scroll' && <>
          <Field name="滚动格数" units="−20 至 20，不含 0">
            <IntInput name="滚动格数" min={-20} max={20} noZero value={s.amount ?? -3} save={amount => update({ amount })}/>
          </Field>
          <label className="checkbox"><input type="checkbox" checked={s.x !== undefined}
            onChange={e => update(e.target.checked ? { x: 0, y: 0 } : { x: undefined, y: undefined })}/>先移动到指定坐标</label>
          {s.x !== undefined && <Coordinates step={s} update={update} interact={interact}/>}
        </>}
        {s.type === 'text' && <Field name="输入内容" units={(s.text?.length ?? 0) + ' / 2000'}>
          <textarea aria-label="输入内容" rows={5} maxLength={2000} value={s.text || ''} placeholder="输入要写入的文字"
            onChange={e => update({ text: e.target.value })}/>
        </Field>}
        {s.type === 'hotkey' && <KeyField step={s} update={update}/>}
        {s.type === 'wait' && <Field name="等待时长" units="0 至 60000">
          <IntInput name="等待时长" min={0} max={60000} value={s.ms ?? 0} suffix="毫秒" save={ms => update({ ms })}/>
        </Field>}
        {s.type === 'repeat' && <Field name="循环次数" units="1 至 100">
          <IntInput name="循环次数" min={1} max={100} suffix="次" value={s.count ?? 1} save={count => update({ count })}/>
        </Field>}
        {s.type === 'if' && <Field name="判断条件">
          <select value={s.condition} onChange={e => update(e.target.value === 'image' ?
            { condition: 'image', image: '', threshold: .85, text: undefined } :
            { condition: 'ocr', text: '', threshold: undefined, image: undefined })}>
            <option value="ocr">屏幕出现文字</option><option value="image">屏幕出现图像</option>
          </select>
        </Field>}
        {(s.type === 'ocr' || s.condition === 'ocr') && <Field name="目标文字">
          <input aria-label="目标文字" maxLength={200} placeholder="例如 确认" value={s.text || ''} onChange={e => update({ text: e.target.value })}/>
        </Field>}
        {(s.type === 'image' || s.condition === 'image') && <ImageField step={s} update={update} interact={interact}/>}
        {(s.type === 'image' || s.type === 'ocr') && <>
          <Field name="找到后">
            <select value={s.action ?? 'click'} onChange={e => update({ action: e.target.value as Step['action'] })}>
              <option value="click">点击目标中心</option><option value="wait">继续下一步，不点击</option>
            </select>
          </Field>
          <Field name="最长等待" units="0 至 60000">
            <IntInput name="最长等待" min={0} max={60000} value={s.timeout ?? 5000} save={timeout => update({ timeout })} suffix="毫秒"/>
          </Field>
        </>}
        {notes[s.type] && <p className="hint">{notes[s.type]}</p>}
        <div className="edit-tools">
          <button className="mini" title="上移一步" disabled={!node.index} onClick={() => offset(node, -1)}><ArrowUp/></button>
          <button className="mini" title="下移一步" disabled={node.index + 1 === node.length} onClick={() => offset(node, 1)}><ArrowDown/></button>
          <button className="mini" title="复制步骤" onClick={() => duplicate(node)}><Copy/></button>
          <button className="mini danger" title="删除步骤" onClick={() => remove(node)}><Trash2/></button>
        </div>
      </> : <p className="hint">在画布上选择步骤，即可调整参数。也可以从动作库拖入新步骤。</p>}
    </div>
    <div className="preferences">
      <label className="checkbox"><input type="checkbox" checked={captureFailure} onChange={e => setCapture(e.target.checked)}/>失败时保存截图</label>
      <button className="link" onClick={failures}>截图目录</button>
    </div>
  </aside>
}
