import {
  MousePointerClick, Mouse, Type, Keyboard, ScanSearch, ScanText, Timer, Repeat2, GitBranch,
} from 'lucide-react'

export const palette = {
  click: { name: '鼠标点击', icon: MousePointerClick, color: 'indigo', tags: '单击 双击 右键 坐标 取点' },
  scroll: { name: '滚动滚轮', icon: Mouse, color: 'indigo', tags: '鼠标 翻页 上下' },
  text: { name: '输入文本', icon: Type, color: 'indigo', tags: '文字 键盘 打字' },
  hotkey: { name: '按下按键', icon: Keyboard, color: 'indigo', tags: '组合键 快捷键 键盘' },
  image: { name: '查找图像', icon: ScanSearch, color: 'teal', tags: '识别 图片 等待 模板 截图 匹配 点击' },
  ocr: { name: '查找文字', icon: ScanText, color: 'teal', tags: '屏幕 OCR 识别 文本 等待 点击' },
  wait: { name: '等待', icon: Timer, color: 'orange', tags: '延迟 时间 暂停' },
  repeat: { name: '循环重复', icon: Repeat2, color: 'purple', tags: '次数 多次' },
  if: { name: '条件判断', icon: GitBranch, color: 'purple', tags: '如果 否则 分支 文字 图像' },
} as const
export type Kind = keyof typeof palette
export const groups: { title: string, kinds: Kind[] }[] = [
  { title: '鼠标与键盘', kinds: ['click', 'scroll', 'text', 'hotkey'] },
  { title: '屏幕识别', kinds: ['image', 'ocr'] },
  { title: '流程控制', kinds: ['wait', 'repeat', 'if'] },
]
export const kinds = Object.keys(palette) as Kind[]
export type Part = 'steps' | 'then' | 'else'
export interface Step {
  id: string
  type: Kind
  enabled?: boolean
  label?: string
  x?: number
  y?: number
  amount?: number
  button?: 'left' | 'right' | 'double'
  keys?: string
  text?: string
  ms?: number
  count?: number
  timeout?: number
  threshold?: number
  image?: string
  action?: 'click' | 'wait'
  condition?: 'image' | 'ocr'
  steps?: Step[]
  then?: Step[]
  else?: Step[]
}
export interface Flow { version: 2, name: string, steps: Step[] }
export type Point = { x: number, y: number }
export interface LogEntry { id: string, level: 'info' | 'success' | 'warning' | 'error', message: string }
export type Result = { status: 'completed' | 'stopped' | 'failed', message: string }
export type StudioEvent = ({ type: 'log' } & LogEntry) | { type: 'status', message: string }
export interface Studio {
  open(): Promise<Flow | null>
  save(flow: Flow): Promise<string | null>
  generate(prompt: string): Promise<Flow>
  image(): Promise<string | null>
  capture(): Promise<string | null>
  point(): Promise<Point | null>
  run(flow: Flow, options: { preview: boolean, captureFailure: boolean }): Promise<Result | null>
  record(): Promise<Step[] | null>
  stop(): Promise<void>
  openFailures(): Promise<void>
  legacy(): Promise<Flow>
  onEvent(listener: (event: StudioEvent) => void): () => void
}
declare global {
  interface Window { studio?: Studio }
}

export function studio() {
  if (!window.studio) throw new Error('此功能需要在 ClickClickClick 桌面应用中使用。')
  return window.studio
}

export const newId = () => crypto.randomUUID().replaceAll('-', '').slice(0, 16)

const defaults: Record<Kind, Partial<Step>> = {
  click: { x: 0, y: 0, button: 'left' },
  scroll: { amount: -3 },
  text: { text: '' },
  hotkey: { keys: 'enter' },
  image: { image: '', threshold: .85, timeout: 5000, action: 'click' },
  ocr: { text: '', timeout: 5000, action: 'click' },
  wait: { ms: 1000 },
  repeat: { count: 3, steps: [] },
  if: { condition: 'ocr', text: '', then: [], else: [] },
}

export function create(type: Kind, args: Partial<Step> = {}): Step {
  return { id: newId(), type, ...defaults[type], ...args }
}
export function example(): Flow {
  return {
    version: 2, name: '每日待办清单',
    steps: [
      create('wait', { ms: 1500 }),
      create('text', { text: '今日待办' }),
      create('hotkey'),
      create('repeat', { steps: [create('text', { text: '□  待办事项' }), create('hotkey')] }),
    ],
  }
}
export function conditionExample(): Flow {
  return {
    version: 2, name: '检查完成状态',
    steps: [create('wait'), create('if', {
      text: '已完成', then: [create('wait', { ms: 500, label: '状态已更新' })],
      else: [create('ocr', { text: '已完成', timeout: 10000, action: 'wait' })],
    })],
  }
}

const clicks = { left: '左键单击', right: '右键单击', double: '左键双击' }
const whenFound = (s: Step) => s.action === 'wait' ? '等待出现' : '找到后点击'
const short = (text: string) => text.length > 48 ? text.slice(0, 48) + '…' : text
export const title = (s: Step) => s.label?.trim() || palette[s.type].name
export const duration = (ms: number) => ms >= 1000 ? (ms / 1000) + ' 秒' : ms + ' 毫秒'
export function describe(s: Step): string {
  switch (s.type) {
    case 'click': return clicks[s.button || 'left'] + '  (' + s.x + ', ' + s.y + ')'
    case 'scroll': return ((s.amount || 0) < 0 ? '向下 ' : '向上 ') + Math.abs(s.amount || 0) + ' 格' +
      (s.x == null ? '' : '  (' + s.x + ', ' + s.y + ')')
    case 'text': return s.text ? '“' + short(s.text) + '”' : '请填写文本'
    case 'hotkey': return (s.keys || '').split('+').map(key => key.charAt(0).toUpperCase() + key.slice(1)).join(' + ')
    case 'wait': return duration(s.ms ?? 0)
    case 'image': return s.image ? whenFound(s) + '   ·   相似度 ≥ ' + Math.round((s.threshold ?? .85) * 100) + '%' : '请选择图像'
    case 'ocr': return s.text ? whenFound(s) + ' “' + short(s.text) + '”' : '请填写目标文字'
    case 'repeat': return '重复 ' + s.count + ' 次'
    case 'if': return s.condition === 'image' ? (s.image ? '如果图像出现' : '请选择判断图像') :
      s.text ? '如果出现 “' + short(s.text) + '”' : '请填写判断文字'
  }
}

export const incomplete = (s: Step) => (s.type === 'text' && !s.text) ||
  (s.type === 'hotkey' && !s.keys) || ((s.type === 'image' || s.condition === 'image') && !s.image) ||
  ((s.type === 'ocr' || s.condition === 'ocr') && !s.text?.trim())

export type Slot = { parent: string | null, part: Part, index: number }
export interface Entry extends Slot {
  step: Step
  depth: number
  length: number
  number: number
}
export function parts(step: Step): Part[] {
  if (step.type === 'repeat') return ['steps']
  if (step.type === 'if') return ['then', 'else']
  return []
}

export function entries(steps: Step[]) {
  const list: Entry[] = []
  function visit(children: Step[], parent: string | null, part: Part, depth: number) {
    children.forEach((step, index) => {
      list.push({ step, index, parent, part, depth, number: list.length + 1, length: children.length })
      for (const branch of parts(step)) visit(step[branch] || [], step.id, branch, depth + 1)
    })
  }
  visit(steps, null, 'steps', 0)
  return list
}

export function copySteps(steps: Step[]): Step[] {
  return steps.map(source => {
    const step = { ...source, id: newId() }
    for (const key of parts(source)) step[key] = copySteps(source[key] || [])
    return step
  })
}

// Copy only the affected branch. Image data and unaffected nodes are shared across undo snapshots.
function updateList(steps: Step[], target: Slot, update: (items: Step[]) => Step[]): Step[] {
  if (!target.parent) return update(steps)
  const parent = entries(steps).find(item => item.step.id === target.parent)
  if (!parent) throw new Error('目标分支已不存在。')
  const patched = { ...parent.step, [target.part]: update(parent.step[target.part] || []) }
  return replaceStep(steps, parent, patched)
}
export function replaceStep(steps: Step[], node: Entry, replacement?: Step): Step[] {
  return updateList(steps, node, items => {
    const next = [...items]
    next.splice(node.index, 1, ...(replacement ? [replacement] : []))
    return next
  })
}

export function insert(steps: Step[], slot: Slot, additions: Step[]): Step[] {
  return updateList(steps, slot, items => {
    const next = [...items]
    next.splice(slot.index, 0, ...additions)
    return next
  })
}
export function move(steps: Step[], from: Entry, to: Slot): Step[] {
  if (entries([from.step]).some(item => item.step.id === to.parent)) {
    throw new Error('不能把步骤移动到自己的分支中。')
  }
  const same = from.parent === to.parent && from.part === to.part
  const index = same && from.index < to.index ? to.index - 1 : to.index
  if (same && from.index === index) return steps
  return insert(replaceStep(steps, from), { ...to, index }, [from.step])
}

export function checkSize(steps: Step[]) {
  const list = entries(steps)
  if (list.length > 300) throw new Error('一个流程最多容纳 300 步。')
  if (list.some(item => item.depth > 5 || (item.depth === 5 && parts(item.step).length))) {
    throw new Error('条件和循环最多嵌套 5 层。')
  }
}
