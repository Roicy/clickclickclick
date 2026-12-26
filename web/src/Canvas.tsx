import { useState, useEffect, type DragEvent, type ReactNode } from 'react'
import {
  Ban, Check, ChevronDown, ChevronRight, CircleAlert, CircleCheck, CirclePause, Copy, Flag,
  GripVertical, Play, Plus, Power, Search, Sparkles, Trash2, X, RotateCcw,
} from 'lucide-react'
import { describe, groups, incomplete, palette, parts, title } from './model'
import type { Entry, Kind, LogEntry, Part, Slot, Step } from './model'

type Payload = { id: string } | { kind: Kind }
const transport = 'application/x-clickclickclick-step'
function begin(event: DragEvent, payload: Payload) {
  event.dataTransfer.setData(transport, JSON.stringify(payload))
  event.dataTransfer.effectAllowed = 'kind' in payload ? 'copy' : 'move'
  document.body.classList.add('dragging')
}
function end() {
  document.body.classList.remove('dragging')
  document.querySelectorAll('.target').forEach(el => el.classList.remove('target'))
}
function dragOver(e: DragEvent, slot: string) {
  if (!e.dataTransfer.types.includes(transport)) return
  e.preventDefault()
  e.stopPropagation()
  const target = document.getElementById(slot)
  if (!target?.classList.contains('target')) {
    document.querySelector('.target')?.classList.remove('target')
    target?.classList.add('target')
  }
}

export function Glyph({ type, size = 19 }: { type: Kind, size?: number }) {
  const { icon: Icon, color } = palette[type]
  return <span className={'glyph ' + color}><Icon size={size} strokeWidth={2}/></span>
}

export function Library({ add, generate, picking = false }: {
  add: (kind: Kind) => void, generate?: () => void, picking?: boolean
}) {
  const [query, search] = useState('')
  const term = query.trim().toLowerCase()
  const matches = groups.map(g => ({ ...g, kinds: g.kinds.filter(k => {
    const def = palette[k]
    return [k, def.name, def.tags, g.title].some(text => text.toLowerCase().includes(term))
  }) }))
  return <div className="palette-box">
    {!picking && <div className="section-head"><h2>动作库</h2><small>拖入或点击添加</small></div>}
    <div className="library-content">
      <div className="search">
        <Search size={16}/>
        <input aria-label="搜索动作" placeholder="搜索动作" autoFocus={picking} value={query} onChange={e => search(e.target.value)}/>
        {query && <button className="mini" aria-label="清空搜索" onClick={() => search('')}><X/></button>}
      </div>
      <div className="categories">
        {matches.map(group => !!group.kinds.length && <section key={group.title}>
          <h3>{group.title}</h3>
          {group.kinds.map(k => <button className="tool" key={k} draggable={!picking}
            onDragStart={event => begin(event, { kind: k })} onDragEnd={end} onClick={() => add(k)}>
            <Glyph type={k} size={17}/>{palette[k].name}
            {picking ? <Plus size={15}/> : <GripVertical size={15}/>}
          </button>)}
        </section>)}
      </div>
      {!matches.some(g => g.kinds.length) && <p className="hint">没有找到动作。试试“鼠标”或“循环”。</p>}
    </div>
    {generate && <button className="magic" onClick={generate}><Sparkles size={17}/>中文生成流程<ChevronRight size={16}/></button>}
  </div>
}

type TreeProps = {
  steps: Step[]
  selected: string
  nodes: Map<string, Entry>
  results?: Map<string, LogEntry['level']>
  current?: string
  select: (id: string) => void
  insertAt: (slot: Slot) => void
  drop: (payload: Payload, slot: Slot) => void
  duplicate: (node: Entry) => void
  remove: (node: Entry) => void
  toggle: (node: Entry) => void
}
const slotId = (slot: Slot) => 'slot-' + (slot.parent || '') + '-' + slot.part + '-' + slot.index
const branchLabel: Record<Part, string> = { steps: '循环执行', then: '满足条件', else: '否则' }

export function FlowCanvas({ steps, nodes, selected, current, results, select, insertAt, drop, duplicate, remove, toggle }: TreeProps) {
  const [folded, fold] = useState(new Set<string>())
  useEffect(() => {
    // Selecting a hidden step from the execution log should reveal the whole path.
    const target = current || selected
    let parent = nodes.get(target)?.parent
    const owners: string[] = []
    while (parent) {
      owners.push(parent)
      parent = nodes.get(parent)?.parent
    }
    if (!owners.length) return
    fold(previous => {
      if (!owners.some(id => previous.has(id))) return previous
      return new Set([...previous].filter(id => !owners.includes(id)))
    })
  }, [selected, current, nodes])
  function collapse(id: string) {
    fold(previous => {
      const next = new Set(previous)
      if (!next.delete(id)) next.add(id)
      return next
    })
  }
  function receive(e: DragEvent, slot: Slot) {
    const data = e.dataTransfer.getData(transport)
    if (!data) return
    e.stopPropagation()
    e.preventDefault()
    end()
    try {
      const payload = JSON.parse(data)
      if (typeof payload?.kind === 'string' && Object.hasOwn(palette, payload.kind)) drop({ kind: payload.kind }, slot)
      else if (typeof payload?.id === 'string' && nodes.has(payload.id)) drop({ id: payload.id }, slot)
    } catch { /* Ignore unrecognized drops from other apps. */ }
  }
  function gap(slot: Slot, empty: boolean) {
    return <div key={slotId(slot)} id={slotId(slot)} className={'socket' + (empty ? ' empty' : '')}
      onDragOver={event => dragOver(event, slotId(slot))} onDrop={event => receive(event, slot)}>
      <button onClick={() => insertAt(slot)} title="在这里插入动作" aria-label="在这里插入动作"><Plus size={13}/>
        {empty && '拖入或添加动作'}
      </button>
    </div>
  }
  function branch(items: Step[], parent: string | null, part: Part): ReactNode {
    const slot = (index: number) => ({ parent, part, index })
    return <>
      {gap(slot(0), !items.length)}
      {items.map((step, index) => {
        const node = nodes.get(step.id)!
        const nested = parts(step)
        const summary = folded.has(step.id)
        const disabled = step.enabled === false
        const result = results?.get(step.id)
        const status = disabled ? 'disabled' : result || ''
        const zone = (e: DragEvent) => {
          const bounds = e.currentTarget.getBoundingClientRect()
          return slot(index + (e.clientY > bounds.top + bounds.height / 2 ? 1 : 0))
        }
        return <div className="segment" key={step.id}>
          <div className={'step-block ' + (nested.length ? 'block ' : '') + status}>
            <div id={'node-' + step.id} data-selected={selected === step.id} data-active={step.id === current}
              className="step" draggable onDragStart={e => begin(e, { id: step.id })} onDragEnd={end}
              onDragOver={e => dragOver(e, slotId(zone(e)))} onDrop={e => receive(e, zone(e))}
              onClick={() => select(step.id)}>
              <GripVertical className="grip" size={16}/>
              <span className="number">{String(node.number).padStart(2, '0')}</span>
              <button className="node-text" aria-pressed={selected === step.id}>
                <Glyph type={step.type}/>
                <span className="text">
                  <strong>{title(step)}</strong>
                  <small>{describe(step)}</small>
                </span>
              </button>
              {disabled ? <CirclePause className="mark" size={17}/> :
                incomplete(step) || result === 'error' ? <CircleAlert className="mark problem" size={17}/> :
                  result === 'success' && <CircleCheck className="mark good" size={17}/>}
              <div className="node-menu" onClick={event => event.stopPropagation()}>
                <button className="mini" title={disabled ? '启用步骤' : '禁用步骤'} onClick={() => toggle(node)}>
                  {disabled ? <Power/> : <Ban/>}
                </button>
                <button className="mini" title="复制步骤" onClick={() => duplicate(node)}><Copy/></button>
                <button className="mini danger" title="删除步骤" onClick={() => remove(node)}><Trash2/></button>
              </div>
              {nested.length > 0 && <button className="mini" title={summary ? '展开分支' : '收起分支'}
                onClick={e => { e.stopPropagation(); select(step.id); collapse(step.id) }}>
                {summary ? <ChevronRight/> : <ChevronDown/>}
              </button>}
            </div>
            {nested.length > 0 && !summary && <div className="nested">
              {nested.map(key => <section key={key} className={'lane lane-' + key}>
                <div className="rail">
                  {key === 'steps' ? <RotateCcw size={13}/> : key === 'then' ? <Check size={13}/> : <X size={13}/>}
                  {branchLabel[key]}
                </div>
                {branch(step[key] || [], step.id, key)}
              </section>)}
            </div>}
          </div>
          {gap(slot(index + 1), false)}
        </div>
      })}
    </>
  }
  return <div className="tree">
    <div className="terminal start"><Play size={12} fill="currentColor"/>开始</div>
    {branch(steps, null, 'steps')}
    <div className="terminal"><Flag size={13}/>结束</div>
  </div>
}
