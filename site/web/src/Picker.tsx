import { useEffect, useRef, useState } from 'react'
import { Icon, P } from './icons'
import type { Mode } from './data'

export const MODE_ICON: Record<Mode, string> = { walk: P.walk, bike: P.bike, transit: P.bus }
const MODE_LIST: [Mode, string][] = [['walk', 'Walk'], ['bike', 'Bike'], ['transit', 'Bus']]

/** Walk / Bike / Bus pills with icons. `small` is the in-card size. */
export function ModeSeg({ mode, setMode, small }: { mode: Mode; setMode: (m: Mode) => void; small?: boolean }) {
  return (
    <div className={'mseg' + (small ? ' sm' : '')} role="radiogroup" aria-label="How you get there">
      {MODE_LIST.map(([k, t]) => (
        <button key={k} role="radio" aria-checked={mode === k} className={mode === k ? 'on' : ''} onClick={() => setMode(k)} title={t}>
          <Icon d={MODE_ICON[k]} size={small ? 14 : 15} sw={1.9} />{t}
        </button>
      ))}
    </div>
  )
}

/** Campus destination picker: a pill that opens a small floating menu (replaces the native <select>). */
export function DestPicker({ value, options, onChange, small, align = 'right' }: {
  value: string; options: [string, string][]; onChange: (k: string) => void; small?: boolean; align?: 'left' | 'right'
}) {
  const [open, setOpen] = useState(false)
  const [hi, setHi] = useState(0)
  const [up, setUp] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  const btn = useRef<HTMLButtonElement>(null)
  const label = options.find((o) => o[0] === value)?.[1] ?? value

  useEffect(() => {
    if (!open) return
    const off = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false) }
    document.addEventListener('mousedown', off)
    return () => document.removeEventListener('mousedown', off)
  }, [open])

  const show = () => {
    const r = btn.current?.getBoundingClientRect()
    setUp(!!r && window.innerHeight - r.bottom < options.length * 34 + 40 && r.top > window.innerHeight - r.bottom)
    setHi(Math.max(0, options.findIndex((o) => o[0] === value))); setOpen(true) }
  const pick = (k: string) => { onChange(k); setOpen(false); btn.current?.focus() }
  const onKey = (e: React.KeyboardEvent) => {
    if (!open) { if (['ArrowDown', 'ArrowUp', 'Enter', ' '].includes(e.key)) { e.preventDefault(); show() } return }
    if (e.key === 'Escape') { e.preventDefault(); setOpen(false); btn.current?.focus() }
    else if (e.key === 'ArrowDown') { e.preventDefault(); setHi((h) => (h + 1) % options.length) }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setHi((h) => (h - 1 + options.length) % options.length) }
    else if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick(options[hi][0]) }
    else if (e.key === 'Tab') setOpen(false)
  }

  return (
    <div className={'dpick' + (small ? ' sm' : '') + (open ? ' open' : '')} ref={box} onKeyDown={onKey}>
      <button ref={btn} className="dpick-btn" aria-haspopup="listbox" aria-expanded={open} onClick={() => (open ? setOpen(false) : show())}>
        <Icon d={P.pin} size={small ? 13 : 14} sw={2} /><span className="dpick-to">to</span><b>{label}</b>
        <span className="dpick-chev"><Icon d={P.down} size={14} sw={2.2} /></span>
      </button>
      {open && (
        <ul className={'dpick-menu ' + align + (up ? ' up' : '')} role="listbox" aria-label="Destination on campus">
          {options.map(([k, t], i) => (
            <li key={k} role="option" aria-selected={k === value} className={(k === value ? 'sel' : '') + (i === hi ? ' hi' : '')}
              onMouseEnter={() => setHi(i)} onMouseDown={(e) => e.preventDefault()} onClick={() => pick(k)}>
              <span>{t}</span>{k === value && <Icon d={P.check} size={14} sw={2.4} />}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
