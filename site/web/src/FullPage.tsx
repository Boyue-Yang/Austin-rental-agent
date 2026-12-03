// "All details" page, design v44 (design canvas Details-v44): score + rating by year, rent vs nearby,
// topic by topic with one excerpt each and a drawer for the reviews, commute, building, nearby.
import { useEffect, useMemo, useState } from 'react'
import { Place, Mode, Campus, TOPICS, DEST_ORDER, BED_LABEL, ratingText, money, pct, distKm, api } from './data'
import { Icon, P, CAT } from './icons'

type Quote = { date: string; stars: number | null; quote: string }
export type FullDetail = {
  id: string; error?: string
  facts: { address?: string; flags?: string[]; prices?: { rent?: Record<string, string>; note?: string } }
  trend: { period: string; reviews: number; avg_stars: number }[]
  nearby: Record<string, { total: number | string | null; places: { name: string; distance_m: number; rating?: number; lat?: number; lng?: number; maps_uri?: string }[] }>
}
type Pol = 'neg' | 'pos'
type TopicReviews = { total: number; reviews: Quote[]; partial: boolean } | { error: string }
const PAGE = 40 // reviews drawn at a time in the drawer

const MIN_TOPIC = 3 // topics mentioned by fewer resident reviews are left out
const STOP = new Set(('the and for that this with was were are but not have has had they them their there here you your our from just very really all ' +
  'when what which would could will been into out about after before because over only also even still than then some more most much any ' +
  'other get got its it\'s i\'m i\'ve don\'t didn\'t can\'t won\'t doesn\'t isn\'t wasn\'t apartment apartments place unit units living live lived ' +
  'months month year years time times like dont didnt cant wont one two three every never always since back make made going well ' +
  'nothing rent room review else day days week weeks already without open left full best great good nice bad amazing love horrible worst ' +
  'terrible literally actually someone anything everything something told said say says lot lots thing things people residents resident ' +
  'building complex management staff office would should being these those where who how why way want need needed').split(' '))

const words = (t: string) => new Set((t.toLowerCase().match(/[a-z][a-z']{3,}/g) ?? []).filter((w) => !STOP.has(w)))

// words that several of these reviews share (at least 2 reviews, at most 3 words)
function keywords(qs: Quote[], topic: string, top = 3) {
  const tname = (TOPICS[topic] ?? '').toLowerCase()
  const df = new Map<string, number>()
  qs.forEach((q) => words(q.quote).forEach((w) => df.set(w, (df.get(w) ?? 0) + 1)))
  return [...df.entries()].filter(([w, n]) => n >= 2 && !tname.includes(w)).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .slice(0, top).map(([w, n]) => ({ w, n }))
}

const longDate = (d: string) => (/^\d{4}-\d{2}-\d{2}/.test(d) ? new Date(d.slice(0, 10) + 'T12:00:00').toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' }) : d)
const stars = (n: number | null) => (n == null ? '' : '★'.repeat(n) + '☆'.repeat(5 - n))
const fmtDate = (d: string) => {
  const m = /^(\d{4})-(\d{2})/.exec(d || '')
  return m ? new Date(+m[1], +m[2] - 1, 1).toLocaleString('en-US', { month: 'short', year: 'numeric' }) : d
}

// the quote with the keyword marked; quotes stay exactly as written
function Marked({ text, word }: { text: string; word?: string }) {
  if (!word) return <>{text}</>
  const parts = text.split(new RegExp(`(\\b${word}\\b)`, 'i'))
  return <>{parts.map((s, i) => (i % 2 ? <mark key={i}>{s}</mark> : <span key={i}>{s}</span>))}</>
}

function useTopicReviews(id: string) {
  const [cache, setCache] = useState<Record<string, TopicReviews>>({})
  const load = (topic: string, pol: Pol) => {
    const k = pol + ':' + topic
    if (cache[k]) return
    setCache((c) => ({ ...c, [k]: { total: 0, reviews: [], partial: true } }))
    // every resident review on this topic (same set the share counts), newest first
    const page = (off: number, acc: Quote[]): Promise<{ total: number; reviews: Quote[] }> =>
      api(`/api/reviews?id=${id}&topic=${topic}&polarity=${pol}&offset=${off}&limit=50`).then((r) => r.json()).then((d) => {
        if (d.error) throw new Error(d.error)
        const all = acc.concat(d.reviews ?? [])
        return (d.reviews ?? []).length > 0 && all.length < d.total ? page(all.length, all) : { total: d.total, reviews: all }
      })
    page(0, []).then((d) => {
      const reviews = d.reviews.slice().sort((a, b) => (b.date || '').localeCompare(a.date || ''))
      setCache((c) => ({ ...c, [k]: { total: d.total, reviews, partial: false } }))
    }).catch(() => setCache((c) => ({ ...c, [k]: { error: 'The review server is not reachable right now.' } })))
  }
  return { cache, load }
}

export function FullPage({ p, d, places, campus, priceDate, reviewsNewest, onClose }: {
  p: Place; d?: FullDetail; places: Place[]; campus: Campus; priceDate: string; reviewsNewest?: string; mode: Mode; onClose: () => void
}) {
  const r = p.residentN >= 10 ? p.resident : null
  const { cache, load } = useTopicReviews(p.id)
  const [drawer, setDrawer] = useState<{ topic: string; pol: Pol; word?: string } | null>(null)
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === 'Escape') (drawer ? setDrawer(null) : onClose()) }
    window.addEventListener('keydown', k)
    return () => window.removeEventListener('keydown', k)
  }, [drawer])

  const extraFlags = d?.facts?.flags ?? []
  const flags = [p.perBed && !extraFlags.some((f) => /per bed/i.test(f)) ? 'Rent is per bed' : '', p.fees == null ? 'Fees not listed' : '', ...extraFlags].filter(Boolean)
  return (
    <div className="full fp" role="dialog" aria-label={p.name}>
      <div className="full-in">
        <button className="back" onClick={onClose}><Icon d={P.back} size={14} sw={2.4} />Back to map</button>
        <div className="fp-head">
          <h1>{p.name}</h1>
          <div className="muted">{p.address}</div>
          {(flags.length > 0 || p.website) && (
            <div className="fp-flags">
              {flags.map((f) => <span key={f} className="fp-flag">{f}</span>)}
              {p.website && <a className="fp-link" href={p.website} target="_blank" rel="noreferrer">Official website<Icon d={P.out} size={12} sw={2.2} /></a>}
            </div>
          )}
        </div>

        <div className="fp-grid">
          <ScoreCard p={p} r={r} />
          <RentCard p={p} places={places} />
          <TopicsCard p={p} cache={cache} load={load} onAll={(topic, pol, word) => setDrawer({ topic, pol, word })} />
          <div className="fp-col">
            <CommuteCard p={p} campus={campus} />
            <BuildingCard p={p} />
          </div>
          <NearbyCard p={p} d={d} />
        </div>
        <div className="fp-date">Reviews from Google{reviewsNewest ? `, newest ${longDate(reviewsNewest)}` : ''} · Rent from Apartments.com, checked {longDate(priceDate)}</div>
      </div>
      {drawer && <Drawer p={p} {...drawer} data={cache[drawer.pol + ':' + drawer.topic]} onClose={() => setDrawer(null)} />}
    </div>
  )
}

const MIN_YEAR = 3 // a year needs this many reviews to be a point on a line

function ScoreCard({ p, r }: { p: Place; r: number | null }) {
  const [tip, setTip] = useState(false)
  const [hl, setHl] = useState<{ k: 'res' | 'all'; x: number; y: number } | null>(null) // line under the pointer
  const total = p.lived + p.shoutouts
  // two lines by year: residents only (the same reviews as the score above) and every Google review,
  // so the gap made by staff thank-yous and tour reviews shows
  const res = new Map((p.years ?? []).filter(([, , n]) => n >= MIN_YEAR).map(([y, v, n]) => [y, { v, n }]))
  const all = new Map((p.yearsAll ?? []).filter(([, , n]) => n >= MIN_YEAR).map(([y, v, n]) => [y, { v, n }]))
  const yrs = [...new Set([...res.keys(), ...all.keys()])].sort((a, b) => a - b)
  const W = 400, H = 122
  const px = (i: number) => 24 + (i * (W - 48)) / Math.max(1, yrs.length - 1)
  const py = (v: number) => 18 + ((5 - v) / 4) * (H - 48)
  const line = (m: typeof res) => yrs.map((y, i) => (m.has(y) ? `${px(i)},${py(m.get(y)!.v)}` : '')).filter(Boolean).join(' ')
  return (
    <section className="fp-card">
      <div className="fp-kick">What residents say</div>
      <div className="fp-score">
        <span className="fp-big" style={{ color: ratingText(r) }}>{r != null ? r.toFixed(1) : '—'}</span>
        <span className="fp-g">Google {p.google?.toFixed(1) ?? '—'}</span>
      </div>
      {r == null && <div className="small muted">Fewer than 10 resident reviews, so no resident score.</div>}
      {total > 0 && (
        <div className="fp-seg-row">
          <div className="fp-seg"><i style={{ flex: p.lived, background: 'var(--brand)' }} /><i style={{ flex: p.shoutouts, background: '#C9CED6' }} /></div>
          <span className="small"><b className="brand-t">{p.lived}</b> <span className="muted">of {total} reviews count</span></span>
          <button className="fp-info" aria-label="How the score is made" onMouseEnter={() => setTip(true)} onMouseLeave={() => setTip(false)} onClick={() => setTip((x) => !x)}>i</button>
          {tip && (
            <div className="fp-tip"><b>{p.lived}</b> reviews by people who lived here (2022+) make the score.
              {p.shoutouts > 0 && <><br /><span>{p.shoutouts} only thank a staff member and are left out.</span></>}</div>
          )}
        </div>
      )}
      {yrs.length >= 2 && (
        <>
          <div className="fp-sub">Stars by year</div>
          <div className="fp-leg">
            <span><i className="res" />People who lived here</span>
            <span><i className="all" />All Google reviews</span>
          </div>
          <div className="fp-chart" onMouseLeave={() => setHl(null)}>
          <svg viewBox={`0 0 ${W} ${H}`} className="fp-trend" role="img" aria-label="Stars by year: residents only and all Google reviews">
            {[1, 3, 5].map((v) => <line key={v} x1="12" x2={W - 12} y1={py(v)} y2={py(v)} stroke="#F0F1F3" />)}
            <polyline fill="none" stroke="#B4BAC3" strokeWidth={hl?.k === 'all' ? 3 : 2} strokeDasharray="4 3" strokeLinejoin="round" points={line(all)} />
            <polyline fill="none" stroke="var(--brand)" strokeWidth={hl?.k === 'res' ? 3 : 2} strokeLinejoin="round" points={line(res)} />
            {/* wide invisible copies of the lines catch the pointer and show what each line counts */}
            {(['all', 'res'] as const).map((k) => (
              <polyline key={k} fill="none" stroke="transparent" strokeWidth="10" strokeLinejoin="round" pointerEvents="stroke" style={{ cursor: 'help' }}
                points={line(k === 'res' ? res : all)}
                onMouseMove={(e) => { const b = e.currentTarget.ownerSVGElement!.getBoundingClientRect(); setHl({ k, x: e.clientX - b.left, y: e.clientY - b.top }) }}
                onClick={(e) => { const b = e.currentTarget.ownerSVGElement!.getBoundingClientRect(); setHl(hl?.k === k ? null : { k, x: e.clientX - b.left, y: e.clientY - b.top }) }} />
            ))}
            {yrs.map((y, i) => {
              const a = all.get(y), b = res.get(y)
              // the higher value is labelled above its point, the lower one below, so the two never collide
              const aUp = !b || (a != null && a.v >= b.v)
              return (
                <g key={y}>
                  {a && <circle cx={px(i)} cy={py(a.v)} r="3.5" fill="#fff" stroke="#B4BAC3" strokeWidth="2"><title>{y}: {a.v.toFixed(2)} stars from all {a.n} Google reviews</title></circle>}
                  {a && <text x={px(i)} y={aUp ? py(a.v) - 9 : py(a.v) + 17} textAnchor="middle" className="fp-tv all">{a.v.toFixed(1)}</text>}
                  {b && <circle cx={px(i)} cy={py(b.v)} r="4" fill="#fff" stroke="var(--brand)" strokeWidth="2"><title>{y}: {b.v.toFixed(2)} stars from {b.n} resident reviews</title></circle>}
                  {b && <text x={px(i)} y={aUp ? py(b.v) + 17 : py(b.v) - 9} textAnchor="middle" className="fp-tv">{b.v.toFixed(1)}</text>}
                  <text x={px(i)} y={H - 2} textAnchor="middle" className="fp-tx">{y}</text>
                </g>
              )
            })}
          </svg>
          {hl && (
            <div className="fp-tip" style={{ left: Math.max(0, hl.x - 120), top: hl.y + 14 }}>
              {hl.k === 'res'
                ? <>People who lived here{r != null ? ': the same reviews as the score above.' : ' (fewer than 10, so no score yet).'}</>
                : <>All Google reviews, including staff thank-yous and tour reviews.</>}
              <br /><span>A year with fewer than {MIN_YEAR} reviews is left off the line. Hover a point for the count.</span>
            </div>
          )}
          </div>
        </>
      )}
    </section>
  )
}

function RentCard({ p, places }: { p: Place; places: Place[] }) {
  // "nearby" = places within 800 m that list the same size; compared on the median starting price
  const rows = Object.entries(BED_LABEL).filter(([b]) => p.rent[b] != null).map(([b, label]) => {
    const comps = places.filter((q) => q.id !== p.id && q.rent[b] != null && q.perBed === p.perBed && distKm(p, q) <= 0.8).map((q) => q.rent[b]).sort((x, y) => x - y)
    const med = comps.length >= 3 ? (comps.length % 2 ? comps[comps.length >> 1] : (comps[comps.length / 2 - 1] + comps[comps.length / 2]) / 2) : null
    return { b, label, v: p.rent[b], diff: med == null ? null : Math.round(p.rent[b] - med) }
  })
  const extra = [
    { icon: 'M7 3h10v18l-2.5-1.5L12 21l-2.5-1.5L7 21zM10 8h4M10 12h4', label: 'Required monthly fees', v: p.fees == null ? 'Not listed' : p.fees === 0 ? 'None' : money(p.fees) + '/mo' },
    { icon: 'M13 3L5 13h6l-1 8 8-10h-6z', label: 'Utilities on top', v: p.utilities ? 'Yes, billed extra' : 'Not listed' },
    { icon: 'M5 4h14v16H5zM10 16V8h3a2.5 2.5 0 0 1 0 5h-3', label: 'Parking', v: p.parking == null ? 'Not listed' : money(p.parking) + '/mo' },
  ]
  return (
    <section className="fp-card">
      <h2>Rent <span className="muted small">{p.perBed ? 'per bed, from' : 'from'}</span></h2>
      {rows.length === 0 && <div className="small muted">No price listed.</div>}
      <table className="fp-tbl"><tbody>
        {rows.map((x) => (
          <tr key={x.b}><td>{x.label}</td><td className="num"><b>{money(x.v)}</b></td>
            <td className={'fp-diff ' + (x.diff == null ? '' : Math.abs(x.diff) <= 25 ? '' : x.diff > 0 ? 'up' : 'down')}>
              {x.diff == null ? <span className="muted">few nearby to compare</span> : Math.abs(x.diff) <= 25 ? 'about the same as nearby' : `${x.diff > 0 ? '+' : '−'}${money(Math.abs(x.diff))} vs nearby`}</td></tr>
        ))}
      </tbody></table>
      <div className="fp-extra">
        {extra.map((e) => (
          <div key={e.label} className="fp-xrow"><Icon d={e.icon} size={15} color="#8A9099" /><span className="grow">{e.label}</span><span className="muted small">{e.v}</span></div>
        ))}
      </div>
      <div className="fp-note">"Nearby" = places within 800 m with the same size, compared on the median starting price. Prices change often; check the official site.</div>
    </section>
  )
}

function TopicsCard({ p, cache, load, onAll }: {
  p: Place; cache: Record<string, TopicReviews>; load: (t: string, pol: Pol) => void; onAll: (t: string, pol: Pol, word?: string) => void
}) {
  const rowsFor = (pol: Pol) => Object.entries(pol === 'neg' ? p.neg : p.pos).map(([t, v]) => ({ t, v, n: Math.round(v * p.lived) }))
    .filter((x) => x.n >= MIN_TOPIC).sort((a, b) => b.v - a.v)
  const neg = rowsFor('neg'), pos = rowsFor('pos')
  const [open, setOpen] = useState<Record<Pol, string | null>>({ neg: neg[0]?.t ?? null, pos: pos[0]?.t ?? null })
  useEffect(() => { (['neg', 'pos'] as Pol[]).forEach((pol) => { const t = open[pol]; if (t) load(t, pol) }) }, [open.neg, open.pos])
  const max = Math.max(0.01, ...neg.map((x) => x.v), ...pos.map((x) => x.v))
  return (
    <section className="fp-card fp-wide">
      <h2>What residents say, topic by topic <span className="muted small">{p.lived} resident reviews · tap a topic to read what they wrote</span></h2>
      {p.lived === 0 && <div className="small muted">No resident reviews yet.</div>}
      <div className="fp-topics">
        {(['neg', 'pos'] as Pol[]).map((pol) => {
          const rows = pol === 'neg' ? neg : pos
          return (
            <div key={pol} className="fp-tcol">
              <div className={'fp-thead ' + pol}>{pol === 'neg' ? 'Complaints' : 'Praise'}</div>
              {rows.length === 0 && <div className="small muted">Nothing mentioned by {MIN_TOPIC}+ resident reviews.</div>}
              {rows.map((x) => {
                const on = open[pol] === x.t
                const data = cache[pol + ':' + x.t]
                return (
                  <div key={x.t} className={'fp-topic' + (on ? ' on' : '')}>
                    <button className="fp-trow" aria-expanded={on} onClick={() => setOpen((o) => ({ ...o, [pol]: on ? null : x.t }))}>
                      <span className="fp-tname">{TOPICS[x.t] ?? x.t}</span>
                      <span className="fp-tbar"><i className={pol} style={{ width: (x.v / max) * 100 + '%' }} /></span>
                      <span className="fp-tnum">{pct(x.v)} <span className="muted">· {x.n}</span></span>
                      <Icon d={P.caret} size={14} color="#9CA3AF" />
                    </button>
                    {on && <TopicBody topic={x.t} pol={pol} n={x.n} data={data} onAll={onAll} />}
                  </div>
                )
              })}
            </div>
          )
        })}
      </div>
      <div className="fp-note">The quotes are the reviewers' own words. Topics come from a review classifier and can be wrong. Topics mentioned by fewer than {MIN_TOPIC} resident reviews are left out.</div>
    </section>
  )
}

function TopicBody({ topic, pol, n, data, onAll }: { topic: string; pol: Pol; n: number; data?: TopicReviews; onAll: (t: string, pol: Pol, word?: string) => void }) {
  const [more, setMore] = useState(false)
  if (!data || ('reviews' in data && data.reviews.length === 0 && data.partial && data.total === 0)) return <div className="fp-tbody small muted">Loading…</div>
  if ('error' in data) return <div className="fp-tbody small muted">{data.error}</div>
  const kws = keywords(data.reviews, topic)
  const q = data.reviews[0]
  return (
    <div className="fp-tbody">
      {kws.length > 0 && (
        <div className="fp-kws"><span className="muted small">Often mentioned</span>
          {kws.map((k) => <button key={k.w} className="fp-kw" onClick={() => onAll(topic, pol, k.w)}>{k.w} <span className="muted">{k.n}</span></button>)}
        </div>
      )}
      {q && (
        <figure className="fp-quote">
          <figcaption className="muted small">{stars(q.stars)} · {fmtDate(q.date)}</figcaption>
          <blockquote className={more ? '' : 'clamp'}>“{q.quote}”</blockquote>
          {q.quote.length > 220 && <button className="fp-more" onClick={() => setMore((m) => !m)}>{more ? 'Show less' : 'Read the whole review'}</button>}
        </figure>
      )}
      <button className="fp-all" onClick={() => onAll(topic, pol)}>See all {n} reviews →</button>
    </div>
  )
}

function Drawer({ p, topic, pol, word, data, onClose }: { p: Place; topic: string; pol: Pol; word?: string; data?: TopicReviews; onClose: () => void }) {
  const [w, setW] = useState<string | undefined>(word)
  const [sort, setSort] = useState<'new' | 'stars'>('new')
  const list = data && 'reviews' in data ? data.reviews : []
  const kws = useMemo(() => keywords(list, topic, 5), [list, topic])
  const [limit, setLimit] = useState(PAGE)
  useEffect(() => setLimit(PAGE), [w, sort])
  const matched = list.filter((q) => !w || new RegExp(`\\b${w}\\b`, 'i').test(q.quote))
    .slice().sort((a, b) => sort === 'new' ? (b.date || '').localeCompare(a.date || '')
      : pol === 'neg' ? (a.stars ?? 9) - (b.stars ?? 9) || (b.date || '').localeCompare(a.date || '')
        : (b.stars ?? 0) - (a.stars ?? 0) || (b.date || '').localeCompare(a.date || ''))
  const shown = matched.slice(0, limit)
  const total = data && 'total' in data ? data.total : null
  return (
    <>
      <div className="fp-backdrop" onClick={onClose} />
      <aside className="fp-drawer" role="dialog" aria-label={`${TOPICS[topic]} reviews`}>
        <div className="fp-dhead">
          <div className="grow">
            <div className="fp-dtitle">{TOPICS[topic]} · {pol === 'neg' ? 'complaints' : 'praise'}</div>
            <div className="muted small">{total != null ? `${total} of ${p.lived} resident reviews` : ''}{w ? ` · ${matched.length} mention “${w}”` : ''}</div>
          </div>
          <button className="fp-x" aria-label="Close" onClick={onClose}><Icon d={P.x} size={16} /></button>
        </div>
        {kws.length > 0 && (
          <div className="fp-kws"><span className="muted small">Often mentioned</span>
            {kws.map((k) => <button key={k.w} className={'fp-kw' + (w === k.w ? ' on' : '')} aria-pressed={w === k.w} onClick={() => setW(w === k.w ? undefined : k.w)}>{k.w} <span className="muted">{k.n}</span></button>)}
          </div>
        )}
        <div className="fp-kws"><span className="muted small">Sort</span>
          <button className={'fp-kw' + (sort === 'new' ? ' on' : '')} onClick={() => setSort('new')}>Newest</button>
          <button className={'fp-kw' + (sort === 'stars' ? ' on' : '')} onClick={() => setSort('stars')}>{pol === 'neg' ? 'Lowest stars' : 'Highest stars'}</button>
        </div>
        <div className="fp-dlist">
          {(!data || ('reviews' in data && data.partial)) && <div className="small muted">Loading…</div>}
          {data && 'error' in data && <div className="small muted">{data.error}</div>}
          {shown.map((q, i) => (
            <figure key={i} className="fp-quote">
              <figcaption className="muted small">{stars(q.stars)} · {fmtDate(q.date)}</figcaption>
              <blockquote>“<Marked text={q.quote} word={w} />”</blockquote>
            </figure>
          ))}
          {matched.length > shown.length && (
            <button className="fp-all" onClick={() => setLimit((n) => n + PAGE)}>Show more ({matched.length - shown.length} left)</button>
          )}
          <div className="fp-note">Reviewers' own words. Topic from a review classifier, which can be wrong.</div>
        </div>
      </aside>
    </>
  )
}

function CommuteCard({ p, campus }: { p: Place; campus: Campus }) {
  const [by, setBy] = useState<Mode>('walk')
  const modes: [Mode, string, string][] = [['walk', 'Walk', P.walk], ['bike', 'Bike', P.bike], ['transit', 'Bus', P.bus]]
  const rows = DEST_ORDER.filter((k) => campus[k]).map((k) => ({ k, name: campus[k].name, c: p.commute?.[k] ?? {} }))
    .sort((a, b) => (a.c[by] ?? 999) - (b.c[by] ?? 999))
  const near = rows.filter((x) => (x.c.walk ?? 999) <= 15).length
  const maxV = Math.max(20, ...rows.map((x) => x.c[by] ?? 0))
  return (
    <section className="fp-card">
      <h2>Getting to campus</h2>
      <div className="small muted">{near} of {rows.length} buildings within a 15 min walk</div>
      <table className="fp-tbl fp-comm">
        <thead><tr><th />{modes.map(([m, label, icon]) => (
          <th key={m}><button className={'fp-sort' + (by === m ? ' on' : '')} aria-pressed={by === m} onClick={() => setBy(m)}><Icon d={icon} size={13} />{label}<span className="ar">{by === m ? '↑' : ''}</span></button></th>
        ))}</tr></thead>
        <tbody>{rows.map((x) => (
          <tr key={x.k}>
            <td><div>{x.name}</div><span className="fp-cbar"><i style={{ width: ((x.c[by] ?? 0) / maxV) * 100 + '%', background: by === 'walk' && (x.c.walk ?? 99) <= 15 ? '#9DB0FF' : '#D5D9E0' }} /></span></td>
            {modes.map(([m]) => <td key={m} className={'num' + (by === m ? ' on' : '')}>{x.c[m] ?? '—'}<span className="muted small"> min</span></td>)}
          </tr>
        ))}</tbody>
      </table>
      <div className="fp-note">Walk and bike from the street network, bus from Google (weekday 8:30 am).</div>
    </section>
  )
}

function BuildingCard({ p }: { p: Place }) {
  const yn = (v: number | null) => (v === 1 ? ['yes', 'Yes'] : v === 0 ? ['no', 'Not listed'] : ['na', 'No data'])
  const items: [string, string[]][] = [
    ['In-unit washer/dryer', yn(p.wd)], ['Gym', yn(p.gym)], ['Pool', yn(p.pool)], ['Pets', yn(p.pets)],
    ['Year built', p.year ? ['yes', String(p.year)] : ['na', 'No data']], ['Managed by', p.mgmt ? ['yes', p.mgmt] : ['na', 'No data']],
  ]
  return (
    <section className="fp-card">
      <h2>Building</h2>
      <div className="fp-bgrid">
        {items.map(([label, [s, v]]) => (
          <div key={label} className="fp-brow">
            <span className={'fp-bi ' + s}>{s === 'yes' ? <Icon d={P.check} size={13} sw={2.4} /> : s === 'no' ? <Icon d={P.x} size={13} sw={2.4} /> : '–'}</span>
            <span className="grow">{label}</span><span className="muted small fp-bv">{v}</span>
          </div>
        ))}
      </div>
    </section>
  )
}

function NearbyCard({ p, d }: { p: Place; d?: FullDetail }) {
  const [hover, setHover] = useState<string | null>(null)
  const cats = Object.entries(d?.nearby ?? {})
  const pts = cats.flatMap(([cat, v]) => v.places.map((x, i) => ({ cat, x, key: cat + i })))
  const S = 220, R = 2000 // svg size, metres to the edge
  // real direction from the apartment (north up); a stable fake angle only if a place has no coordinates
  const ang = (x: { name: string; lat?: number; lng?: number }) => {
    if (x.lat != null && x.lng != null) return Math.atan2(-(x.lat - p.lat), (x.lng - p.lng) * Math.cos((p.lat * Math.PI) / 180))
    let h = 0; for (const c of x.name) h = (h * 31 + c.charCodeAt(0)) % 3600; return (h / 3600) * Math.PI * 2
  }
  return (
    <section className="fp-card">
      <h2>Nearby <span className="muted small">within 2 km</span></h2>
      {!d && <div className="small muted">Loading…</div>}
      {d && cats.length === 0 && <div className="small muted">No nearby places on file.</div>}
      {pts.length > 0 && (
        <svg viewBox={`0 0 ${S} ${S}`} className="fp-near" role="img" aria-label="Nearby places by distance">
          {[500, 1000, 2000].map((m) => <circle key={m} cx={S / 2} cy={S / 2} r={(m / R) * (S / 2 - 8)} fill="none" stroke="#DADDE2" strokeDasharray="2 4" />)}
          {[500, 1000].map((m) => <text key={m} x={S / 2 + 3} y={S / 2 - (m / R) * (S / 2 - 8) - 3} className="fp-tx">{m < 1000 ? m + ' m' : m / 1000 + ' km'}</text>)}
          {pts.map(({ cat, x, key }) => {
            const rr = (Math.min(x.distance_m, R) / R) * (S / 2 - 8), a = ang(x)
            return <circle key={key} cx={S / 2 + rr * Math.cos(a)} cy={S / 2 + rr * Math.sin(a)} r={hover === key ? 6 : 4.5}
              fill={CAT[cat]?.color ?? '#999'} stroke="#fff" strokeWidth="1.5" onMouseEnter={() => setHover(key)} onMouseLeave={() => setHover(null)}>
              <title>{x.name} · {Math.round(x.distance_m)} m{x.rating ? ' · ' + x.rating + '★' : ''}</title></circle>
          })}
          <circle cx={S / 2} cy={S / 2} r="7" fill="var(--brand)" stroke="#fff" strokeWidth="2" />
        </svg>
      )}
      <div className="fp-nlist">
        {cats.map(([cat, v]) => (
          <details key={cat} className="fp-ncat">
            <summary><i style={{ background: CAT[cat]?.color }} />{CAT[cat]?.label ?? cat}<span className="muted small">{v.total ?? v.places.length}</span><Icon d={P.caret} size={14} color="#9CA3AF" /></summary>
            <div className="fp-nrows">
              {v.places.map((x, i) => {
                const inner = <><span className="fp-nn">{x.name}</span><span className="fp-nr">{x.rating ? <>{x.rating.toFixed(1)}<span className="st">★</span></> : ''}</span><span className="fp-nd">{x.distance_m < 1000 ? Math.round(x.distance_m) + ' m' : (x.distance_m / 1000).toFixed(1) + ' km'}</span></>
                return x.maps_uri
                  ? <a key={i} className="fp-nrow" href={x.maps_uri} target="_blank" rel="noreferrer" title="Open in Google Maps">{inner}</a>
                  : <div key={i} className="fp-nrow">{inner}</div>
              })}
            </div>
          </details>
        ))}
      </div>
      <div className="fp-note">North is up. Hover a dot for its name; open a category for the list.</div>
    </section>
  )
}
