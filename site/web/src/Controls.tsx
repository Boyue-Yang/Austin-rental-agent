import { useEffect, useRef, useState } from 'react'
import { Icon, P } from './icons'
import { Campus, Mode, DEST_ORDER, BED_LABEL } from './data'

export type Bed = 'any' | 'studio' | '1b' | '2b' | '3b' | '4b_plus'
export const BEDS: [Bed, string][] = [['any', 'Any size'], ['studio', 'Studio'], ['1b', '1 bed'], ['2b', '2 beds'], ['3b', '3 beds'], ['4b_plus', '4+ beds']]
export const MODE_INFO: Record<Mode, { label: string; icon: string }> = {
  walk: { label: 'Walk', icon: P.walk }, bike: { label: 'Bike', icon: P.bike }, transit: { label: 'Bus', icon: P.bus },
}
const MODES: Mode[] = ['walk', 'bike', 'transit']
const bedShort = (b: Bed) => (b === 'any' ? 'Any size' : BED_LABEL[b])

type Props = {
  campus: Campus; dest: string; setDest: (d: string) => void; mode: Mode; setMode: (m: Mode) => void
  bed: Bed; setBed: (b: Bed) => void
}

function useOutside(open: boolean, close: () => void) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const f = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) close() }
    const k = (e: KeyboardEvent) => { if (e.key === 'Escape') close() }
    document.addEventListener('mousedown', f); document.addEventListener('keydown', k)
    return () => { document.removeEventListener('mousedown', f); document.removeEventListener('keydown', k) }
  }, [open])
  return ref
}

/** "Bike to GDC" chip with a menu: mode tabs on top, destinations below. */
export function CommuteChip({ campus, dest, setDest, mode, setMode, align = 'left' }: Props & { align?: 'left' | 'right' }) {
  const [open, setOpen] = useState(false)
  const ref = useOutside(open, () => setOpen(false))
  return (
    <div className="dd" ref={ref}>
      <button className={'dd-btn' + (open ? ' open' : '')} aria-expanded={open} onClick={() => setOpen(!open)}>
        <Icon d={MODE_INFO[mode].icon} size={16} sw={2} />
        <span>{MODE_INFO[mode].label} to <b>{campus[dest].name}</b></span>
        <Icon d={P.caret} size={14} sw={2.2} color="#9CA3AF" />
      </button>
      {open && (
        <div className={'dd-menu ' + align}>
          <div className="dd-label">How you get there</div>
          <div className="mode-tabs">
            {MODES.map((m) => (
              <button key={m} className={m === mode ? 'on' : ''} onClick={() => setMode(m)}>
                <Icon d={MODE_INFO[m].icon} size={18} sw={2} /><span>{MODE_INFO[m].label}</span>
              </button>
            ))}
          </div>
          <div className="dd-label">Where you go most</div>
          {DEST_ORDER.map((k) => (
            <button key={k} className={'dd-item' + (k === dest ? ' on' : '')} onClick={() => { setDest(k); setOpen(false) }}>
              <span className="dd-dot"><Icon d={P.bull} size={11} sw={2.4} color="#fff" /></span>{campus[k].name}
              {k === dest && <Icon d={P.check} size={15} sw={2.6} color="#1F55D6" />}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

/** "1 bed" chip with a short menu. */
export function BedChip({ bed, setBed, align = 'left' }: Pick<Props, 'bed' | 'setBed'> & { align?: 'left' | 'right' }) {
  const [open, setOpen] = useState(false)
  const ref = useOutside(open, () => setOpen(false))
  return (
    <div className="dd" ref={ref}>
      <button className={'dd-btn' + (open ? ' open' : '') + (bed !== 'any' ? ' set' : '')} aria-expanded={open} onClick={() => setOpen(!open)}>
        <Icon d={P.bed} size={16} sw={2} /><span>{bedShort(bed)}</span><Icon d={P.caret} size={14} sw={2.2} color="#9CA3AF" />
      </button>
      {open && (
        <div className={'dd-menu narrow ' + align}>
          <div className="dd-label">Unit size, for rent</div>
          {BEDS.map(([k, t]) => (
            <button key={k} className={'dd-item' + (k === bed ? ' on' : '')} onClick={() => { setBed(k); setOpen(false) }}>
              {t}{k === bed && <Icon d={P.check} size={15} sw={2.6} color="#1F55D6" />}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

/** Variant B: settings appear under the map-colour switch only for the mode that uses them. */
export function ContextPanel(props: Props & { colorBy: 'rating' | 'rent' | 'commute' }) {
  if (props.colorBy === 'rent') return (
    <div className="ctx card-ish">
      {BEDS.map(([k]) => <button key={k} className={k === props.bed ? 'on' : ''} onClick={() => props.setBed(k)}>{k === 'any' ? 'Any' : k === '4b_plus' ? '4+' : k === 'studio' ? 'Studio' : k[0] + ' bd'}</button>)}
    </div>
  )
  if (props.colorBy === 'commute') return (
    <div className="ctx ctx-col card-ish">
      <div className="ctx-row">
        {MODES.map((m) => (
          <button key={m} className={'ic' + (m === props.mode ? ' on' : '')} aria-label={MODE_INFO[m].label} title={MODE_INFO[m].label} onClick={() => props.setMode(m)}>
            <Icon d={MODE_INFO[m].icon} size={17} sw={2} />
          </button>
        ))}
        <span className="ctx-sep" />
        <span className="muted small">to</span>
      </div>
      <div className="ctx-wrap">
        {DEST_ORDER.map((k) => <button key={k} className={k === props.dest ? 'on' : ''} onClick={() => props.setDest(k)}>{props.campus[k].name}</button>)}
      </div>
    </div>
  )
  return null
}

/** Destination picker as a custom menu (replaces the native select). */
export function DestMenu({ campus, dest, setDest, prefix, align = 'left', plain = false }: {
  campus: Campus; dest: string; setDest: (d: string) => void; prefix?: string; align?: 'left' | 'right'; plain?: boolean
}) {
  const [open, setOpen] = useState(false)
  const ref = useOutside(open, () => setOpen(false))
  return (
    <div className="dd" ref={ref}>
      <button className={(plain ? 'dd-plain' : 'dd-btn') + (open ? ' open' : '')} aria-expanded={open} aria-haspopup="listbox" onClick={() => setOpen(!open)}>
        {prefix && <span className="muted">{prefix}</span>}<b>{campus[dest].name}</b><Icon d={P.caret} size={14} sw={2.2} color="#9CA3AF" />
      </button>
      {open && (
        <div className={'dd-menu narrow ' + align} role="listbox">
          <div className="dd-label">Where you go most</div>
          {DEST_ORDER.map((k) => (
            <button key={k} role="option" aria-selected={k === dest} className={'dd-item' + (k === dest ? ' on' : '')} onClick={() => { setDest(k); setOpen(false) }}>
              <span className="dd-dot"><Icon d={P.bull} size={11} sw={2.4} color="#fff" /></span>{campus[k].name}
              {k === dest && <Icon d={P.check} size={15} sw={2.6} color="#1F55D6" />}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

/** Basemap picker: a round button in the map corner, menu opens upward. */
export function BasemapMenu({ value, set, options }: { value: string; set: (v: string) => void; options: { id: string; name: string; swatch: string[] }[] }) {
  const [open, setOpen] = useState(false)
  const ref = useOutside(open, () => setOpen(false))
  return (
    <div className="dd basemap" ref={ref}>
      <button className={'bm-btn card-ish' + (open ? ' open' : '')} aria-expanded={open} aria-label="Map style" title="Map style" onClick={() => setOpen(!open)}>
        <Icon d={P.layers} size={18} sw={2} />
      </button>
      {open && (
        <div className="dd-menu bm-menu" role="listbox">
          <div className="dd-label">Map style</div>
          <div className="bm-grid">
            {options.map((o) => (
              <button key={o.id} role="option" aria-selected={o.id === value} className={'bm-opt' + (o.id === value ? ' on' : '')} onClick={() => { set(o.id); setOpen(false) }}>
                <span className="bm-sw" style={{ background: `linear-gradient(135deg, ${o.swatch[0]} 0 45%, ${o.swatch[1]} 45% 70%, ${o.swatch[2]} 70%)` }} />
                <span>{o.name}</span>
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
