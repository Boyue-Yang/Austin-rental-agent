import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { marked } from 'marked'
import DOMPurify from 'dompurify'
import MapView, { Pill, Poi, BASEMAPS } from './MapView'
import { Icon, P, CAT } from './icons'
import { Bed, BEDS, CommuteChip, BedChip, ContextPanel, DestMenu, MODE_INFO, BasemapMenu } from './Controls'
import {
  Data, Place, Mode, TOPICS, DEST_ORDER, MIN_REVIEWS, LOW_SAMPLE, ratingColor, ratingText, residentScore, short,
  api, money, pct, distKm, BED_LABEL, COST, COMM, gmapsDir, DEST_ORDER as DESTS, rentFor,
} from './data'

type Step = { tool: string; arguments: Record<string, unknown>; result?: unknown }
type Chat = { q: string; status: 'running' | 'done' | 'error'; live: string[]; answer?: string; ids: string[]; steps: Step[]; error?: string; seconds?: number }
type Quote = { date: string; stars: number; quote: string }
function hideSplash() {
  // index.html owns the start screen (first visit: product intro with an Explore button; later visits: a short loader)
  const w = window as unknown as { splashReady?: () => void }
  if (w.splashReady) return w.splashReady()
  document.getElementById('splash')?.remove()
}

type Detail = {
  id: string; error?: string
  facts: { address?: string; flags?: string[]; prices?: { rent?: Record<string, string>; note?: string }; fees?: Record<string, unknown> }
  trend: { period: string; reviews: number; avg_stars: number }[]
  nearby: Record<string, { total: number | string | null; places: { name: string; distance_m: number; rating?: number; user_rating_count?: number; lat?: number; lng?: number; maps_uri?: string }[] }>
}
type Evidence = { property?: string; topic?: string; reviews_with_this_label?: number; reviews?: Quote[]; error?: string }
type ServerCompare = { key_differences?: string[]; complaint_quotes?: Record<string, string[]>; error?: string }

const TOOL_LABEL: Record<string, string> = {
  resolve_property: 'Finding the place', search_properties: 'Searching listings', get_property: 'Reading the listing',
  research_property: 'Reading resident reviews', compare_properties: 'Building a comparison',
  get_review_evidence: 'Pulling review quotes', search_reviews: 'Searching reviews', get_nearby: 'Looking at what is nearby',
  run_sql: 'Querying the database',
}
const SUGGEST = ['Quiet 1BR under $1,400 near GDC', 'Is Moontower any good?', 'Compare Sabina and River Oaks']
const MODES: [Mode, string][] = [['bike', 'Bike'], ['walk', 'Walk'], ['transit', 'Bus']]

function md(text: string) {
  return { __html: DOMPurify.sanitize(marked.parse(text, { async: false }) as string) }
}

export default function App() {
  const [data, setData] = useState<Data | null>(null)
  const [loadError, setLoadError] = useState('')
  const [agentOn, setAgentOn] = useState<boolean | null>(null)
  const [waking, setWaking] = useState(false)
  const [basemap, setBasemapState] = useState(() => { try { return localStorage.getItem('ri_basemap') || 'light' } catch { return 'light' } })
  const setBasemap = (v: string) => { setBasemapState(v); try { localStorage.setItem('ri_basemap', v) } catch { /* private mode */ } }
  const [colorBy, setColorBy] = useState<'rating' | 'rent' | 'commute'>('rating')
  const [dest, setDest] = useState('gdc')
  const [mode, setMode] = useState<Mode>('bike')
  const [bed, setBed] = useState<Bed>('any')
  const ui = new URLSearchParams(location.search).get('ui') ?? 'top'
  const [draft, setDraft] = useState('')
  const [hi, setHi] = useState(0)
  const [sugOpen, setSugOpen] = useState(false)
  const [turns, setTurns] = useState<Chat[]>([])
  const [cur, setCur] = useState(0)
  const chat: Chat | null = turns[cur] ?? null
  const running = turns.some((t) => t.status === 'running')
  const fresh = useRef(true) // the next question starts a new conversation on the server
  const [sel, setSel] = useState<string | null>(null)
  const [tab, setTab] = useState<'neg' | 'pos'>('neg')
  const [details, setDetails] = useState<Record<string, Detail>>({})
  const [ev, setEv] = useState<{ id: string; topic: string; pol: 'neg' | 'pos'; from: 'place' | 'compare' } | null>(null)
  const [evData, setEvData] = useState<Evidence | null>(null)
  const [cmp, setCmp] = useState<string[]>([])
  const [pick, setPick] = useState(false)
  const [view, setView] = useState<'rail' | 'compare'>('rail')
  const [cmpTopic, setCmpTopic] = useState<string | null>(null)
  const [serverCmp, setServerCmp] = useState<ServerCompare | null>(null)
  const [fit, setFit] = useState<{ ids: string[]; key: string }>({ ids: [], key: '' })
  const [routes, setRoutes] = useState<Record<string, Record<string, Partial<Record<Mode, [number, number][]>>> | null>>({})
  const [showRoute, setShowRoute] = useState(true)
  const [full, setFull] = useState<string | null>(null)
  const scroller = useRef<HTMLDivElement>(null)

  // full page lives at #/p/P123 so it can be linked
  useEffect(() => {
    const read = () => { const m = location.hash.match(/^#\/p\/(P\d+)$/); setFull(m ? m[1] : null) }
    read()
    window.addEventListener('hashchange', read)
    return () => window.removeEventListener('hashchange', read)
  }, [])

  useEffect(() => {
    fetch('/data/places.json').then((r) => r.json()).then(setData).catch(() => { setLoadError('Could not load the apartment data.'); hideSplash() })
    // the assistant runs on a free server that sleeps when idle; keep asking for up to ~3 minutes while it wakes
    let tries = 0, stop = false, timer = 0
    const check = () => api('/api/health').then((r) => r.json()).then((h) => setAgentOn(!!h.agent)).catch(() => {
      if (stop) return
      if (++tries >= 18) return setAgentOn(false)
      setWaking(true)
      timer = window.setTimeout(check, 10000)
    })
    check()
    // the start screen stays until the map has drawn (or 8 s, so a slow map never blocks the page)
    window.addEventListener('map-ready', hideSplash)
    const t = window.setTimeout(hideSplash, 8000)
    return () => { stop = true; clearTimeout(timer); clearTimeout(t); window.removeEventListener('map-ready', hideSplash) }
  }, [])

  const byId = useMemo(() => new Map((data?.places ?? []).map((p) => [p.id, p])), [data])
  const near = useMemo(() => {
    if (!data) return []
    const tower = data.campus.tower
    return data.places.filter((p) => distKm(p, tower) < 1.8 && residentScore(p) != null)
      .sort((a, b) => (residentScore(b) ?? 0) - (residentScore(a) ?? 0)).slice(0, 30).map((p) => p.id)
  }, [data])

  const listIds = chat?.status === 'done' && chat.ids.length ? chat.ids.filter((id) => byId.has(id)) : near
  // warm the details of the first places in the list (two at a time) so opening one is usually instant
  useEffect(() => {
    const ids = listIds.slice(0, 6).filter((id) => !asked.current.has(id))
    if (!ids.length) return
    let stop = false
    const t = setTimeout(async () => {
      for (let i = 0; i < ids.length && !stop; i += 2) await Promise.all(ids.slice(i, i + 2).map(loadDetail))
    }, 1200)
    return () => { stop = true; clearTimeout(t) }
  }, [listIds.slice(0, 6).join()])
  const listTitle = chat?.status === 'done' && chat.ids.length ? `${listIds.length} places in this answer` : 'Places near UT'

  // --- loading a place's detail and evidence
  // one request per place, shared by clicks, hovers and the prefetch below (details live on the slower backend)
  const asked = useRef(new Set<string>())
  const loadDetail = (id: string) => {
    if (asked.current.has(id)) return Promise.resolve()
    asked.current.add(id)
    return api(`/api/property/${id}`).then((r) => r.json()).then((d) => setDetails((x) => ({ ...x, [id]: d })))
      .catch(() => { asked.current.delete(id); setDetails((x) => ({ ...x, [id]: { id, error: 'offline', facts: {}, trend: [], nearby: {} } })) })
  }
  useEffect(() => { if (sel) { if (details[sel]?.error) asked.current.delete(sel); loadDetail(sel) } }, [sel])
  useEffect(() => {
    const id = sel ?? full
    if (!id || id in routes) return
    fetch(`/routes/${id}.json`).then((r) => (r.ok ? r.json() : null)).then((d) => setRoutes((x) => ({ ...x, [id]: d })))
      .catch(() => setRoutes((x) => ({ ...x, [id]: null })))
  }, [sel, full])
  useEffect(() => { if (full) { if (details[full]?.error) asked.current.delete(full); loadDetail(full) } }, [full])
  useEffect(() => {
    if (!ev) return
    setEvData(null)
    api(`/api/evidence?id=${ev.id}&topic=${ev.topic}&polarity=${ev.pol}&k=10`).then((r) => r.json()).then(setEvData)
      .catch(() => setEvData({ error: 'The review server is not reachable.' }))
  }, [ev])
  useEffect(() => {
    if (view !== 'compare' || cmp.length < 2) return
    setServerCmp(null)
    api('/api/compare', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ids: cmp }) })
      .then((r) => r.json()).then(setServerCmp).catch(() => setServerCmp({ error: 'offline' }))
  }, [view, cmp.join(',')])
  useEffect(() => { scroller.current?.scrollTo({ top: 0 }) }, [sel, view, ev?.topic, ev?.id])
  useEffect(() => { if (near.length) setFit({ ids: near.slice(0, 12), key: 'near' }) }, [near])

  // --- actions
  const openPlace = (id: string) => {
    if (pick) return toggleCmp(id)
    setSel(id); setEv(null); setView('rail'); setTab('neg'); setFit({ ids: [id], key: 'sel' + id + Date.now() })
  }
  const toggleCmp = (id: string) => setCmp((c) => (c.includes(id) ? c.filter((x) => x !== id) : c.length >= 3 ? c : [...c, id]))
  const openCompare = () => {
    if (cmp.length < 2) return
    setView('compare'); setPick(false); setSel(null); setEv(null); setCmpTopic(null); setFit({ ids: cmp, key: 'cmp' + cmp.join() })
  }

  const startOver = () => {
    setTurns([]); setCur(0); fresh.current = true
    setSel(null); setEv(null); setView('rail'); setFit({ ids: near.slice(0, 12), key: 'home' + Date.now() })
  }
  const showTurn = (i: number) => {
    setCur(i); setSel(null); setEv(null); setView('rail')
    const t = turns[i]
    if (t?.ids.length) setFit({ ids: t.ids.slice(0, 10), key: 'turn' + i + Date.now() })
  }

  /** Ask a question; `at` re-asks in place of a failed turn. */
  async function ask(q: string, at?: number) {
    q = q.trim()
    if (!q || running) return
    setDraft(''); setSel(null); setEv(null); setView('rail')
    const c: Chat = { q, status: 'running', live: [], ids: [], steps: [] }
    const idx = at ?? turns.length
    const setChat = (f: (x: Chat) => Chat) => setTurns((t) => t.map((x, i) => (i === idx ? f(x) : x)))
    setTurns((t) => (at != null ? t.map((x, i) => (i === at ? c : x)) : [...t, c]))
    setCur(idx)
    const reset = fresh.current
    fresh.current = false
    try {
      const res = await api('/api/ask', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ question: q, reset }) })
      if (!res.ok || !res.body) {
        const e = await res.json().catch(() => ({}))
        throw new Error(e.error || `The server answered ${res.status}.`)
      }
      const reader = res.body.getReader()
      const dec = new TextDecoder()
      let buf = ''
      for (;;) {
        const { value, done } = await reader.read()
        if (done) break
        buf += dec.decode(value, { stream: true })
        let i
        while ((i = buf.indexOf('\n')) >= 0) {
          const line = buf.slice(0, i).trim()
          buf = buf.slice(i + 1)
          if (!line) continue
          const e = JSON.parse(line)
          if (e.type === 'tool_start') setChat((x) => ({ ...x, live: [...x.live, e.tool] }))
          if (e.type === 'error') throw new Error(e.error)
          if (e.type === 'answer') {
            const found: string[] = (e.property_ids || []).filter((id: string) => byId.has(id))
            // the tools return every place they looked at; the map should frame the ones the answer actually names
            const named = namedIn(e.answer || '', found, byId)
            const ids = named.length ? named : found
            setChat((x) => ({ ...x, status: 'done', answer: e.answer, ids, steps: e.steps || [], seconds: e.seconds }))
            const cmpStep = (e.steps || []).find((s: Step) => s.tool === 'compare_properties')
            if (cmpStep && ids.length >= 2) { setCmp(ids.slice(0, 3)) }
            if (ids.length) setFit({ ids: ids.slice(0, 10), key: 'ans' + Date.now() })
          }
        }
      }
    } catch (err) {
      setChat((x) => ({ ...x, status: 'error', error: (err as Error).message }))
    }
  }

  // search box: place names open instantly; anything else goes to the assistant
  const qn = norm(draft).trim()
  const looksLikeQuestion = /\?|^(is|are|what|which|how|where|why|who|should|can|does|do|compare|find|show|any|tell|best|cheap|quiet)\b/i.test(draft.trim()) || draft.trim().split(/\s+/).length >= 5
  const qpad = ' ' + qn + ' '
  const placeHits = qn.length >= 2 && data ? data.places.map((p) => {
      const n = norm(p.name), s = norm(short(p.name))
      // the typed text is part of a name ("moon"), or a name is inside a typed question ("is moontower any good")
      const at = Math.min(...[n, s].map((k) => { const i = k.indexOf(qn); return i < 0 ? Infinity : i }),
        ...[n, s].filter((k) => k.trim().length >= 5 && qpad.includes(k)).map(() => 50))
      return [at, p] as [number, Place]
    }).filter((x) => x[0] < Infinity).sort((x, y) => x[0] - y[0] || (y[1].residentN - x[1].residentN)).slice(0, 5).map((x) => x[1].id) : []
  const sugs: { kind: 'place' | 'ask'; id?: string }[] = qn.length < 2 ? [] : looksLikeQuestion
    ? [{ kind: 'ask' }, ...placeHits.slice(0, 3).map((id) => ({ kind: 'place' as const, id }))]
    : [...placeHits.map((id) => ({ kind: 'place' as const, id })), { kind: 'ask' }]
  const defHi = 0
  const hiNow = hi >= 0 && hi < sugs.length ? hi : defHi
  const showSug = sugOpen && sugs.length > 0
  function runSug(i: number) {
    const s = sugs[i >= 0 && i < sugs.length ? i : defHi]
    if (!draft.trim()) return
    setSugOpen(false); setHi(-1)
    if (s?.kind === 'place' && s.id) { setDraft(''); openPlace(s.id) } else ask(draft)
  }

  if (loadError) return <div className="fatal">{loadError}</div>
  if (!data) return null // the start screen in index.html covers this

  // --- derived view data
  const place = sel ? byId.get(sel) : undefined
  const detail = sel ? details[sel] : undefined
  const cmpPlaces = cmp.map((id) => byId.get(id)!).filter(Boolean)
  const railCompare = view === 'compare' && cmpPlaces.length >= 2 && !ev
  const colW = railCompare ? 660 : 420
  const showTray = (cmp.length > 0 || pick) && view !== 'compare'

  const scoreOf = (p: Place) => {
    if (colorBy === 'rent') { const v = rentFor(p, bed); return { v: v ? '$' + (v / 1000).toFixed(1) + 'k' + (p.perBed ? '/bed' : '') : '—', c: '#111827' } }
    if (colorBy === 'commute') { const m = p.commute?.[dest]?.[mode]; return { v: m != null ? m + ' min' : '—', c: '#111827' } }
    const r = residentScore(p)
    return { v: r != null ? r.toFixed(1) + '★' : 'few reviews', c: ratingText(r) }
  }
  // the list (and the answer's place rows) use the brand blue for 4+; the map keeps its own rating colours
  const listScore = (p: Place) => {
    const s = scoreOf(p)
    const r = residentScore(p)
    return colorBy === 'rating' && r != null && r >= 4 ? { ...s, c: '#3D5BE0' } : s
  }
  const routeCoords = place && showRoute && mode !== 'transit' && !ev && view === 'rail' ? routes[place.id]?.[dest]?.[mode] : undefined
  const route = routeCoords ? { coords: routeCoords, key: place!.id + dest + mode } : null
  const pois: Poi[] = place && detail?.nearby && !ev && view === 'rail' ? Object.entries(detail.nearby).flatMap(([cat, v]) =>
    v.places.filter((x) => x.lat != null && x.lng != null).slice(0, 4).map((x) => ({
      lat: x.lat!, lng: x.lng!, cat, name: x.name, url: x.maps_uri ?? null,
      sub: `${Math.round(x.distance_m)} m${x.rating ? ' · ' + x.rating + '★' : ''}`,
    }))) : []
  const pillIds = Array.from(new Set([...(sel ? [sel] : []), ...(view === 'compare' ? cmp : []), ...listIds.slice(0, 10)]))
  const pills: Pill[] = pillIds.map((id) => {
    const p = byId.get(id)!
    const on = id === sel || (view === 'compare' && cmp.includes(id))
    const s = scoreOf(p)
    const r = residentScore(p)
    const gap = r != null && p.google != null && p.google - r >= 0.8
    // places the answer names carry their name on the map, like the selected one
    const named = chat?.status === 'done' && chat.ids.includes(id)
    return {
      id, lat: p.lat, lng: p.lng, label: on || named ? short(p.name) : '', score: s.v, scoreColor: s.c,
      dot: ratingColor(r) ?? '#AEB5BF', google: colorBy === 'rating' && (on || gap) && p.google != null ? 'Google ' + p.google.toFixed(1) : null,
      googleHot: gap, selected: on, key: on || named,
    }
  })

  const legend: { title: string; items: { c: string | null; t: string }[] } =
    colorBy === 'rent' ? { title: bed === 'any' ? 'Rent from' : `${BEDS.find((b) => b[0] === bed)![1]} from`, items: [{ c: COST[0], t: '< $900' }, { c: COST[2], t: '$1.2–1.6k' }, { c: COST[4], t: '$2.2k+' }, { c: null, t: 'no price' }] }
      : colorBy === 'commute' ? { title: `${MODES.find((m) => m[0] === mode)![1]} to ${data.campus[dest].name}`, items: [{ c: COMM[0], t: '≤ 5 min' }, { c: COMM[2], t: '≤ 15' }, { c: COMM[4], t: '20+' }, { c: null, t: 'no data' }] }
        : { title: 'Residents', items: [{ c: '#5B7CFF', t: '4+' }, { c: '#F4B740', t: '3–4' }, { c: '#EF5A4A', t: 'under 3' }, { c: null, t: 'too few reviews' }] }

  return (
    <div className="app">
      <MapView basemap={basemap} places={data.places} campus={data.campus} colorBy={colorBy} dest={dest} mode={mode} bed={bed} pills={pills} pois={pois} route={route}
        fitIds={fit.ids} fitKey={fit.key} fitDest={fit.key.startsWith('sel')} leftInset={colW} onPick={openPlace} />

      {/* ---------------- left column */}
      <div className="col" style={{ width: colW }}>
        <form className="search" onSubmit={(e) => { e.preventDefault(); runSug(hi) }}>
          <button type="button" className="home" aria-label="Start over" onClick={startOver}>
            <Icon d={P.home} size={18} sw={2.4} color="#fff" />
          </button>
          <input value={draft} onChange={(e) => { setDraft(e.target.value); setSugOpen(true); setHi(-1) }} onFocus={() => setSugOpen(true)} onBlur={() => setTimeout(() => setSugOpen(false), 150)}
            onKeyDown={(e) => {
              if (e.key === 'ArrowDown') { e.preventDefault(); setHi((h) => Math.min(sugs.length - 1, (h < 0 ? defHi : h) + 1)) }
              if (e.key === 'ArrowUp') { e.preventDefault(); setHi((h) => Math.max(0, (h < 0 ? defHi : h) - 1)) }
              if (e.key === 'Escape') setSugOpen(false)
            }}
            placeholder={turns.length ? 'Find a place, or ask a follow-up' : 'Find a place, or ask a question'} aria-label="Find a place or ask a question" role="combobox" aria-expanded={showSug} />
          {draft.trim() && <span className="enter-hint">↵ {sugs[hiNow]?.kind === 'place' ? 'Open' : 'Ask AI'}</span>}
          <button className="send" aria-label={sugs[hiNow]?.kind === 'place' ? 'Open place' : 'Ask AI'} disabled={!draft.trim() || (running && sugs[hiNow]?.kind !== 'place')}><Icon d={P.send} size={16} sw={2.4} color="#fff" /></button>
          {showSug && (
            <div className="sug" role="listbox">
              {sugs.map((s, i) => (
                <button type="button" key={s.kind + (s.id ?? '')} role="option" aria-selected={i === hiNow} className={'sug-row' + (i === hiNow ? ' on' : '') + (s.kind === 'ask' ? ' ask' : '')}
                  onMouseDown={(e) => { e.preventDefault(); runSug(i) }} onMouseEnter={() => setHi(i)}>
                  {s.kind === 'place'
                    ? <><span className="sug-dot" style={{ background: ratingColor(residentScore(byId.get(s.id!)!)) ?? '#AEB5BF' }} /><span className="sug-main"><b>{short(byId.get(s.id!)!.name)}</b><span>{byId.get(s.id!)!.address.split(',')[0]}</span></span><span className="sug-tag">Place</span></>
                    : <><span className="sug-ai">AI</span><span className="sug-main"><b>Ask: “{draft.trim()}”</b><span>{running ? 'Wait for the current answer' : 'Reads reviews and listings, about 20 s'}</span></span></>}
                </button>
              ))}
            </div>
          )}
        </form>

        {ui === 'c' && !railCompare && !ev && (
          <div className="prefs">
            <CommuteChip {...{ campus: data.campus, dest, setDest, mode, setMode, bed, setBed }} />
            <BedChip bed={bed} setBed={setBed} />
          </div>
        )}
        <div className="scroll" ref={scroller}>
          {ev ? <EvidenceView ev={ev} data={evData} place={byId.get(ev.id)!} onBack={() => setEv(null)} /> :
            railCompare ? (
              <CompareView places={cmpPlaces} dest={dest} mode={mode} destName={data.campus[dest].name} topic={cmpTopic}
                setTopic={setCmpTopic} server={serverCmp} onClose={() => setView('rail')}
                onRemove={(id) => { const c = cmp.filter((x) => x !== id); setCmp(c); if (c.length < 2) setView('rail') }}
                onOpen={openPlace} onEvidence={(id, topic, pol) => setEv({ id, topic, pol, from: 'compare' })}
                onAsk={() => ask('Compare ' + cmpPlaces.map((p) => p.name).join(' and '))} agentOn={!!agentOn} />
            ) : place ? (
              <PlaceView p={place} d={detail} dest={dest} mode={mode} destName={data.campus[dest].name} tab={tab} setTab={setTab}
                inCmp={cmp.includes(place.id)} onCmp={() => toggleCmp(place.id)}
                campus={data.campus} setDest={setDest} setMode={setMode} bed={bed}
                destPt={data.campus[dest]} hasRoute={!!routes[place.id]?.[dest]?.[mode]} showRoute={showRoute} setShowRoute={setShowRoute}
                onFull={() => { location.hash = '/p/' + place.id }}
                backLabel={chat?.status === 'done' ? 'Back to answer' : 'All places'} onBack={() => { setSel(null); if (chat?.status === 'done' && chat.ids.length) setFit({ ids: chat.ids.slice(0, 10), key: 'back' + Date.now() }) }}
                onAsk={() => ask(`Tell me about ${place.name}. What are the pros and cons?`)} agentOn={!!agentOn}
                onEvidence={(topic, pol) => setEv({ id: place.id, topic, pol, from: 'place' })} />
            ) : (
              <>
                <TurnLine turns={turns} cur={cur} onPick={showTurn} onNew={startOver} />
                {chat && <AnswerCard key={cur} chat={chat} onRetry={() => ask(chat.q, cur)}
                  places={[]} scoreOf={listScore} onOpen={openPlace} />}
                {!chat && (
                  <div className="chips">
                    {SUGGEST.map((s) => <button key={s} className="chip" onClick={() => ask(s)}>{s}</button>)}
                  </div>
                )}
                {agentOn === null && waking && !chat && <div className="note">Starting the assistant. After a quiet spell this can take about a minute. The map, list and compare work already.</div>}
                {agentOn === false && !chat && <div className="note">The assistant is offline here. The map, list and compare still work.</div>}
                {<>
                <div className="list-head"><b>{listTitle}</b><span>{colorBy === 'rating' ? 'by residents' : colorBy === 'rent' ? (bed === 'any' ? 'rent from' : BEDS.find((b) => b[0] === bed)![1].toLowerCase() + ' from') : `${MODES.find((m) => m[0] === mode)![1].toLowerCase()} to ${data.campus[dest].name}`}</span></div>
                {listIds.map((id) => {
                  const p = byId.get(id)!
                  const on = cmp.includes(id)
                  const s = listScore(p)
                  return (
                    <div key={id} className={'card row' + (on ? ' picked' : '')}>
                      <button className="row-hit" aria-label={p.name} onClick={() => openPlace(id)} onMouseEnter={() => loadDetail(id)} onFocus={() => loadDetail(id)} />
                      {(pick || on) && (
                        <button className="tick" aria-label={on ? 'Remove from compare' : 'Add to compare'} aria-pressed={on} onClick={() => toggleCmp(id)}>
                          <span className={on ? 'on' : ''}>{on && <Icon d={P.check} size={13} sw={3} />}</span>
                        </button>
                      )}
                      <div className="row-main"><div className="row-name">{short(p.name)}</div>
                        <div className="row-sub">{p.residentN >= MIN_REVIEWS ? `${p.residentN} resident reviews` : 'few resident reviews'} · Google {p.google?.toFixed(1) ?? '—'}</div></div>
                      <div className="row-score" style={{ color: s.c }}>{s.v}</div>
                    </div>
                  )
                })}
                </>}
              </>
            )}
        </div>
      </div>

      {/* ---------------- top right: map colour and commute */}
      <div className="controls">
        <div className="seg card-ish">
          {([['rating', 'Residents'], ['rent', 'Rent'], ['commute', 'Commute']] as const).map(([k, t]) => (
            <button key={k} className={colorBy === k ? 'on' : ''} onClick={() => setColorBy(k)}>{t}</button>
          ))}
        </div>
        {ui === 'old' && (
          <div className="seg card-ish">
            <label htmlFor="dst">Going to</label>
            <select id="dst" value={dest} onChange={(e) => setDest(e.target.value)}>
              {DEST_ORDER.map((k) => <option key={k} value={k}>{data.campus[k].name}</option>)}
            </select>
            {MODES.map(([k, t]) => <button key={k} className={mode === k ? 'on' : ''} onClick={() => setMode(k)}>{t}</button>)}
          </div>
        )}
        {ui === 'top' && (
          <div className="seg card-ish">
            <DestMenu campus={data.campus} dest={dest} setDest={setDest} prefix="Going to" align="right" plain />
            <span className="seg-sep" />
            {(['walk', 'bike', 'transit'] as Mode[]).map((k) => (
              <button key={k} className={'mode-btn' + (mode === k ? ' on' : '')} title={MODE_INFO[k].label} onClick={() => setMode(k)}>
                <Icon d={MODE_INFO[k].icon} size={16} sw={2} />{MODE_INFO[k].label}
              </button>
            ))}
          </div>
        )}
        {ui === 'a' && (
          <div className="seg card-ish sentence">
            <CommuteChip {...{ campus: data.campus, dest, setDest, mode, setMode, bed, setBed }} align="right" />
            <span className="sep" />
            <BedChip bed={bed} setBed={setBed} align="right" />
          </div>
        )}
        {ui === 'b' && <ContextPanel {...{ campus: data.campus, dest, setDest, mode, setMode, bed, setBed, colorBy }} />}
      </div>

      {/* ---------------- legend */}
      <BasemapMenu value={basemap} set={setBasemap} options={BASEMAPS} />
      <div className="legend card-ish">
        <span className="muted">{legend.title}</span>
        {legend.items.map((i) => <span key={i.t} className="lg"><i style={i.c ? { background: i.c } : { background: '#fff', border: '1.5px solid #AEB5BF' }} />{i.t}</span>)}
      </div>

      {/* ---------------- compare entry and tray, page centre */}
      {!showTray && view !== 'compare' && !ev && (
        <button className="cmp-start card-ish" onClick={() => setPick(true)}><Icon d={P.compare} size={17} />Compare places</button>
      )}
      {showTray && (
        <div className="tray card-ish">
          <span className="muted tray-ic"><Icon d={P.compare} size={16} /></span>
          {pick && cmp.length === 0 && <span className="tray-hint">Tap 2 or 3 places to compare</span>}
          {cmpPlaces.map((p) => (
            <span key={p.id} className="tray-chip">{short(p.name)}
              <button aria-label={'Remove ' + p.name} onClick={() => toggleCmp(p.id)}><Icon d={P.x} size={13} sw={2.2} /></button></span>
          ))}
          {cmp.length === 1 && <span className="tray-more"><Icon d={P.plus} size={13} sw={2.2} />Add one more</span>}
          <button className="tray-go" disabled={cmp.length < 2} onClick={openCompare}>Compare{cmp.length > 1 ? ' ' + cmp.length : ''}</button>
          <button className="tray-x" aria-label="Stop comparing" onClick={() => { setPick(false); setCmp([]) }}><Icon d={P.x} size={15} sw={2.2} /></button>
        </div>
      )}
      {full && byId.get(full) && (
        <FullPage p={byId.get(full)!} d={details[full]} campus={data.campus} mode={mode}
          onClose={() => { history.replaceState(null, '', location.pathname + location.search); setFull(null) }}
          onEvidence={(topic, pol) => { const id = full; history.replaceState(null, '', location.pathname); setFull(null); setSel(id); setEv({ id, topic, pol, from: 'place' }) }} />
      )}
    </div>
  )
}

// ============================================================================ answer
const norm = (t: string) => ' ' + t.toLowerCase().replace(/&/g, ' and ').replace(/[^a-z0-9]+/g, ' ').replace(/\bthe\b/g, ' ').replace(/\s+/g, ' ').trim() + ' '
/** Places whose name appears in the answer text, in the order the answer mentions them. */
function namedIn(answer: string, ids: string[], byId: Map<string, Place>) {
  const text = norm(answer)
  const hits: [number, string][] = []
  for (const id of ids) {
    const p = byId.get(id)
    if (!p) continue
    const keys = [norm(p.name), norm(short(p.name))].filter((k) => k.trim().length >= 4)
    const at = Math.min(...keys.map((k) => { const i = text.indexOf(k); return i < 0 ? Infinity : i }))
    if (at < Infinity) hits.push([at, id])
  }
  return hits.sort((a, b) => a[0] - b[0]).map((h) => h[1])
}

/** E: earlier questions fold into one line; open it to switch turns or start over. */
function TurnLine({ turns, cur, onPick, onNew }: { turns: Chat[]; cur: number; onPick: (i: number) => void; onNew: () => void }) {
  const [open, setOpen] = useState(false)
  useEffect(() => setOpen(false), [turns.length])
  if (turns.length < 2) return null
  const others = turns.length - 2
  const label = cur > 0
    ? <>Follow-up to: <span className="tl-q">{turns[cur - 1].q}</span>{others > 0 && <span className="tl-more"> · {others} more</span>}</>
    : <>First question<span className="tl-more"> · {turns.length - 1} follow-up{turns.length > 2 ? 's' : ''}</span></>
  return (
    <div className="turns">
      <button className={'tl' + (open ? ' open' : '')} aria-expanded={open} onClick={() => setOpen(!open)}>
        <Icon d={P.clock} size={14} sw={2.2} color="#6B7280" /><span className="tl-text">{label}</span>
        <Icon d={P.caret} size={14} sw={2.4} color="#9CA3AF" />
      </button>
      {open && (
        <div className="card tl-list">
          {turns.map((t, i) => (
            <button key={i} className={'tl-item' + (i === cur ? ' on' : '')} aria-current={i === cur} onClick={() => { onPick(i); setOpen(false) }}>
              <span className="tl-n">{i + 1}</span><span className="tl-iq">{t.q}</span>
              <span className="tl-c">{t.status === 'running' ? '…' : t.status === 'error' ? 'failed' : t.ids.length ? `${t.ids.length} place${t.ids.length > 1 ? 's' : ''}` : ''}</span>
            </button>
          ))}
          <div className="tl-sep" />
          <button className="tl-item tl-new" onClick={() => { onNew(); setOpen(false) }}><Icon d={P.pen} size={13} sw={2.2} />Start a new chat</button>
        </div>
      )}
    </div>
  )
}

function AnswerCard({ chat, onRetry, places, scoreOf, onOpen }: {
  chat: Chat; onRetry: () => void; places: Place[]; scoreOf: (p: Place) => { v: string; c: string }; onOpen: (id: string) => void
}) {
  const box = useRef<HTMLDivElement>(null)
  const [long, setLong] = useState(false)
  const [all, setAll] = useState(false)
  useLayoutEffect(() => { const b = box.current; if (b) setLong(b.scrollHeight > b.clientHeight + 4) }, [chat.answer])
  return (
    <div className="card answer">
      <div className="q">{chat.q}</div>
      {chat.status === 'running' && (
        <div className="steps">
          <div className="thinking"><span className="pulse" />{chat.live.length ? TOOL_LABEL[chat.live[chat.live.length - 1]] ?? 'Working' : 'Thinking'}…</div>
          {chat.live.length > 1 && <div className="muted small">{chat.live.slice(0, -1).map((t) => TOOL_LABEL[t] ?? t).join(' · ')}</div>}
        </div>
      )}
      {chat.status === 'error' && (
        <div className="err">{chat.error} <button className="link" onClick={onRetry}>Try again</button></div>
      )}
      {chat.status === 'done' && chat.answer && (
        <>
          <div ref={box} className={'md' + (all ? '' : ' clamp') + (long && !all ? ' faded' : '')} dangerouslySetInnerHTML={md(chat.answer)} />
          {long && <button className="link read-all" onClick={() => setAll(!all)}>{all ? 'Show less' : 'Read all'}<Icon d={P.caret} size={13} sw={2.4} /></button>}
          {places.length > 0 && (
            <div className="ans-places">
              <span className="muted small">{places.length} place{places.length > 1 ? 's' : ''} in this answer</span>
              {places.map((p) => { const s = scoreOf(p); return (
                <button key={p.id} className="mini" onClick={() => onOpen(p.id)}>
                  <i style={{ background: ratingColor(residentScore(p)) ?? '#AEB5BF' }} />
                  <span className="mini-name">{short(p.name)}</span>
                  <b style={{ color: s.c }}>{s.v}</b><Icon d={P.chevron} size={14} sw={2.4} color="#9CA3AF" />
                </button>) })}
            </div>
          )}
          {chat.steps.length > 0 && (
            <div className="based"><span className="muted small">Based on</span>
              {Array.from(new Set(chat.steps.map((s) => TOOL_LABEL[s.tool] ?? s.tool))).map((t) => <span key={t} className="tag">{t}</span>)}
            </div>
          )}
        </>
      )}
    </div>
  )
}

// ============================================================================ place
function PlaceView(props: {
  p: Place; d?: Detail; dest: string; mode: Mode; destName: string; tab: 'neg' | 'pos'; setTab: (t: 'neg' | 'pos') => void
  inCmp: boolean; onCmp: () => void; backLabel: string; onBack: () => void; onAsk: () => void; agentOn: boolean
  onEvidence: (topic: string, pol: 'neg' | 'pos') => void
  campus: Data['campus']; setDest: (d: string) => void; setMode: (m: Mode) => void; bed: Bed
  destPt: { lat: number; lng: number }; hasRoute: boolean; showRoute: boolean; setShowRoute: (b: boolean) => void; onFull: () => void
}) {
  const { p, d } = props
  const r = residentScore(p)
  const rec = d?.trend?.find((t) => t.period === 'last 12 months')
  const old = d?.trend?.find((t) => t.period !== 'last 12 months')
  const rates = props.tab === 'neg' ? p.neg : p.pos
  const rows = Object.entries(rates).map(([t, v]) => ({ t, v, n: Math.round(v * p.lived) }))
    .filter((x) => x.n >= Math.max(3, Math.round(0.05 * p.lived))).sort((a, b) => b.v - a.v).slice(0, 5)
  return (
    <>
      <div className="card ident">
        <div className="ident-bar">
          <button className="back" onClick={props.onBack}><Icon d={P.back} size={14} sw={2.4} />{props.backLabel}</button>
          <button className={'cmp-chip' + (props.inCmp ? ' on' : '')} aria-pressed={props.inCmp} onClick={props.onCmp}>
            <span className="box">{props.inCmp && <Icon d={P.check} size={12} sw={3} />}</span>Compare
          </button>
        </div>
        <div className="ident-title"><h1>{p.name}</h1><div className="muted">{p.address}</div></div>
        {d?.facts?.flags && d.facts.flags.length > 0 && <div className="flags">{d.facts.flags.map((f) => <span key={f} className="tag warn">{f}</span>)}</div>}
        <div className="actions">
          <button className="primary" disabled={!props.agentOn} onClick={props.onAsk}><Icon d={P.chat} size={15} />Ask about it</button>
          <button className="secondary" onClick={props.onFull}><Icon d={P.page} size={15} />All details</button>
          {p.website && <a className="secondary" href={p.website} target="_blank" rel="noreferrer" title="Official website"><Icon d={P.globe} size={15} />Website</a>}
        </div>
      </div>

      <div className="card">
        <div className="muted small">What residents say</div>
        <div className="big-row">
          <div className="big" style={{ color: ratingText(r) }}>{r != null ? r.toFixed(1) : '—'}</div>
          <div className="muted">Google {p.google?.toFixed(1) ?? '—'}</div>
        </div>
        <ScoreSource p={p} scored={r != null} />
        {rec && old && <div className="small muted">Last 12 months {rec.avg_stars}★ ({rec.reviews}) · earlier {old.avg_stars}★ ({old.reviews}), all Google reviews</div>}
      </div>

      <RentCard p={p} d={d} />

      <div className="card">
        <div className="card-head"><span className="muted small">Getting to</span>
          <DestMenu campus={props.campus} dest={props.dest} setDest={props.setDest} plain />
          <span className="grow" />
          {props.mode === 'transit' || !props.hasRoute
            ? <a className="soft" href={gmapsDir(p, props.destPt, props.mode)} target="_blank" rel="noreferrer"><Icon d={P.route} size={14} />{props.mode === 'transit' ? 'Bus route' : 'Route'}<Icon d={P.out} size={12} sw={2.4} /></a>
            : <button className={'soft' + (props.showRoute ? ' on' : '')} aria-pressed={props.showRoute} onClick={() => props.setShowRoute(!props.showRoute)}>
                <Icon d={P.route} size={14} />{props.showRoute ? 'Route on map' : 'Show route'}</button>}
        </div>
        <div className="vtabs" role="tablist">
          {(['walk', 'bike', 'transit'] as Mode[]).map((m) => {
            const v = p.commute?.[props.dest]?.[m]
            return (
              <button key={m} role="tab" aria-selected={m === props.mode} className={m === props.mode ? 'on' : ''} onClick={() => props.setMode(m)}>
                <span className="vt-top"><Icon d={MODE_INFO[m].icon} size={15} sw={2} />{MODE_INFO[m].label}</span>
                <span className="vt-val">{v ?? '—'}<small> min</small></span>
              </button>
            )
          })}
        </div>
      </div>

      <div className="card">
        <div className="tabs">
          <button className={props.tab === 'neg' ? 'on' : ''} onClick={() => props.setTab('neg')}>Complaints</button>
          <button className={props.tab === 'pos' ? 'on' : ''} onClick={() => props.setTab('pos')}>Praise</button>
          <span className="muted small grow right">{p.lived} resident reviews</span>
        </div>
        {rows.length === 0 && <div className="small muted">Nothing comes up often enough to call it a pattern.</div>}
        {rows.map((x, i) => (
          <button key={x.t} className="topic-row" onClick={() => props.onEvidence(x.t, props.tab)}>
            <span className="rank">{i + 1}</span>
            <span className="grow">{TOPICS[x.t]}<span className="bar"><i style={{ width: Math.min(100, x.v * 200) + '%', background: props.tab === 'neg' ? '#EF5A4A' : '#5B7CFF' }} /></span></span>
            <span className="small muted">{pct(x.v)} · {x.n}</span>
            <Icon d={P.chevron} size={14} color="#9CA3AF" />
          </button>
        ))}
        <div className="small muted">Tap a row to read the reviews behind it. Shares come from a review classifier.</div>
      </div>

      <div className="card">
        <div className="muted small">Nearby, within 2 km{d?.nearby && Object.keys(d.nearby).length > 0 ? ' · the closest are on the map' : ''}</div>
        {!d && <div className="small muted">Loading…</div>}
        {d?.error && <div className="small muted">Nearby places need the server.</div>}
        {d?.nearby && Object.entries(d.nearby).map(([cat, v]) => v.places.length > 0 && (
          <div key={cat} className="near">
            <img className="near-img" src={`/icons/${cat}-soft.webp`} alt="" />
            <div className="grow"><div className="near-cat">{CAT[cat]?.label ?? cat} <span className="muted small">{v.total} within 2 km</span></div>
              <div className="small muted">{v.places.slice(0, 3).map((x, i) => <span key={i}>{i > 0 && ' · '}{x.maps_uri ? <a href={x.maps_uri} target="_blank" rel="noreferrer">{x.name}</a> : x.name} ({Math.round(x.distance_m)} m{x.rating ? ', ' + x.rating + '★' : ''})</span>)}</div></div>
          </div>
        ))}
      </div>
    </>
  )
}

// ============================================================================ evidence
// one line: which Google reviews the resident score uses; details in an (i) popover
function ScoreSource({ p, scored }: { p: Place; scored: boolean }) {
  const [open, setOpen] = useState(false)
  const total = p.googleN ?? 0
  if (!scored || total < p.residentN) return <div className="small">{scored ? `Average stars from ${p.residentN} reviews written by people who lived here (2022+).` : `Only ${p.residentN} reviews from people who lived here, too few for a score.`}</div>
  const other = Math.max(0, total - p.residentN - p.shoutouts)
  return (
    <div className="src" onMouseLeave={() => setOpen(false)}>
      <div className="src-bar" aria-hidden>
        <i style={{ flex: p.residentN, background: 'var(--brand)' }} />
        {p.shoutouts > 0 && <i style={{ flex: p.shoutouts, background: '#C9CDD3' }} />}
        {other > 0 && <i style={{ flex: other, background: '#E9EBEE' }} />}
      </div>
      <span className="small muted src-txt"><b>{p.residentN}</b> of {total} reviews count</span>
      <button className="src-i" aria-label="How the score is made" aria-expanded={open} onMouseEnter={() => setOpen(true)} onClick={() => setOpen(!open)}>
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round"><circle cx="12" cy="12" r="9" /><path d="M12 11v5M12 8h.01" /></svg>
      </button>
      {open && <div className="src-pop" role="tooltip"><b>{p.residentN}</b> reviews by people who lived here (2022+) make the score.<span>{p.shoutouts > 0 ? `${p.shoutouts} only thank a staff member` : ''}{p.shoutouts > 0 && other > 0 ? ' and ' : ''}{other > 0 ? `${other} others` : ''} {p.shoutouts + other === 1 ? 'is' : 'are'} left out.</span></div>}
    </div>
  )
}

function EvidenceView({ ev, data, place, onBack }: { ev: { id: string; topic: string; pol: 'neg' | 'pos'; from: string }; data: Evidence | null; place: Place; onBack: () => void }) {
  const rate = (ev.pol === 'neg' ? place.neg : place.pos)[ev.topic]
  return (
    <>
      <div className="card ident">
        <button className="back" onClick={onBack}><Icon d={P.back} size={14} sw={2.4} />{ev.from === 'compare' ? 'Compare' : short(place.name)}</button>
        <div className="ev-title">
          <div className={'kind ' + ev.pol}>{ev.pol === 'neg' ? 'Complaint' : 'Praise'} · {short(place.name)}</div>
          <h1>{TOPICS[ev.topic]}</h1>
          <div className="small muted">{data?.reviews_with_this_label ?? Math.round((rate ?? 0) * place.lived)} of {place.lived} resident reviews {ev.pol === 'neg' ? 'complain about this' : 'praise this'} ({pct(rate)}). {ev.pol === 'neg' ? 'Lowest stars first.' : 'Highest stars first.'}</div>
        </div>
      </div>
      {!data && <div className="card small muted">Loading reviews…</div>}
      {data?.error && <div className="card small muted">{data.error}</div>}
      {data?.reviews && [...data.reviews].sort((a, b) => (ev.pol === 'neg' ? (a.stars || 0) - (b.stars || 0) : (b.stars || 0) - (a.stars || 0)) || (b.date > a.date ? 1 : -1)).map((q, i) => (
        <div key={i} className="card quote">
          <div className="small muted">{'★'.repeat(q.stars || 0)}<span className="faint">{'★'.repeat(5 - (q.stars || 0))}</span> · {q.date}</div>
          <div>“{q.quote}”</div>
        </div>
      ))}
      {data?.reviews && <div className="note">Labels come from a classifier and can be wrong. The quotes are the reviewers’ own words.</div>}
    </>
  )
}

// ============================================================================ compare
function CompareView(props: {
  places: Place[]; dest: string; mode: Mode; destName: string; topic: string | null; setTopic: (t: string) => void
  server: ServerCompare | null; onClose: () => void; onRemove: (id: string) => void; onOpen: (id: string) => void
  onEvidence: (id: string, topic: string, pol: 'neg' | 'pos') => void; onAsk: () => void; agentOn: boolean
}) {
  const ps = props.places
  const cols = `92px repeat(${ps.length}, minmax(0, 1fr))`
  type Cell = { v: string; n: number | null }
  const row = (label: string, cells: Cell[], best: 'min' | 'max' | null) => {
    const nums = cells.map((c) => c.n).filter((x): x is number => x != null)
    const target = best && nums.length > 1 ? (best === 'min' ? Math.min(...nums) : Math.max(...nums)) : null
    const spread = nums.length > 1 ? Math.max(...nums) - Math.min(...nums) : 0
    return { label, cells: cells.map((c) => ({ ...c, win: target != null && spread > 0 && c.n === target })) }
  }
  const modeWord = props.mode === 'transit' ? 'Bus' : props.mode === 'bike' ? 'Bike' : 'Walk'
  const rows = [
    row('Residents', ps.map((p) => { const r = residentScore(p); return { v: r != null ? r.toFixed(1) + '★' : 'few reviews', n: r } }), 'max'),
    row('Google', ps.map((p) => ({ v: p.google != null ? p.google.toFixed(1) : '—', n: null })), null),
    row('Rent from', ps.map((p) => ({ v: money(p.rentMin) + (p.perBed ? ' /bed' : ''), n: p.rentMin })), 'min'),
    row('Required fees', ps.map((p) => ({ v: p.fees ? money(p.fees) + '/mo' : p.fees === 0 ? 'none listed' : 'no data', n: p.fees })), 'min'),
    row(`${modeWord} to ${props.destName}`, ps.map((p) => { const m = p.commute?.[props.dest]?.[props.mode]; return { v: m != null ? m + ' min' : '—', n: m ?? null } }), 'min'),
    row('Year built', ps.map((p) => ({ v: p.year ? String(p.year) : '—', n: p.year })), 'max'),
    row('In-unit W/D', ps.map((p) => ({ v: p.wd === 1 ? 'yes' : p.wd === 0 ? 'not listed' : 'no data', n: null })), null),
    row('Resident reviews', ps.map((p) => ({ v: String(p.lived), n: null })), null),
  ]
  const gapOf = (t: string) => { const v = ps.map((p) => p.neg[t]).filter((x) => x != null); return v.length > 1 ? Math.round((Math.max(...v) - Math.min(...v)) * 100) : 0 }
  const sorted = Object.keys(TOPICS).map((t) => [t, gapOf(t)] as const).sort((a, b) => b[1] - a[1])
  const ct = props.topic ?? sorted[0][0]
  const vals = ps.map((p) => ({ p, neg: p.neg[ct] ?? 0, pos: p.pos[ct] ?? 0 }))
  const ok = vals.filter((x) => x.p.lived >= LOW_SAMPLE)
  const win = (ok.length ? ok : vals).reduce((a, b) => (b.neg < a.neg ? b : a))
  const even = gapOf(ct) < 5
  const label = TOPICS[ct].replace(/^(?!AC)\w/, (m) => m.toLowerCase())
  return (
    <>
      <div className="card">
        <div className="cmp-head"><span className="muted small">Side by side</span>
          <button className="ghost" disabled={!props.agentOn} onClick={props.onAsk}><Icon d={P.chat} size={14} />Ask the assistant</button>
          <button className="x" aria-label="Close compare" onClick={props.onClose}><Icon d={P.x} size={14} sw={2.2} /></button></div>
        <div className="grid head" style={{ gridTemplateColumns: cols }}>
          <span />
          {ps.map((p) => (
            <span key={p.id} className="cmp-name"><button className="link-strong" onClick={() => props.onOpen(p.id)}>{short(p.name)}</button>
              <button className="x small" aria-label={'Remove ' + p.name} onClick={() => props.onRemove(p.id)}><Icon d={P.x} size={12} sw={2.2} /></button></span>
          ))}
        </div>
        {rows.map((r) => (
          <div key={r.label} className="grid" style={{ gridTemplateColumns: cols }}>
            <span className="muted small">{r.label}</span>
            {r.cells.map((c, i) => <span key={i} className={c.win ? 'win' : ''}>{c.v}{c.win && <Icon d={P.check} size={13} sw={2.6} color="#3D5BE0" />}</span>)}
          </div>
        ))}
      </div>

      <div className="card">
        <div className="cmp-head"><b>Compare a specific thing</b><span className="muted small">from resident reviews</span></div>
        <div className="muted small">Sorted by where these places differ most</div>
        <div className="chiprow">
          {sorted.map(([t, g]) => (
            <button key={t} className={'chip' + (t === ct ? ' on' : '')} onClick={() => props.setTopic(t)}>{TOPICS[t]}<span>{g >= 1 ? g + ' pts' : 'even'}</span></button>
          ))}
        </div>
        <div className="verdict">{even ? `They are about even on ${label}.` : `${short(win.p.name)} gets the fewest ${label} complaints.`}</div>
        {vals.map(({ p, neg, pos }) => (
          <div key={p.id} className="tc">
            <div className="tc-name">{short(p.name)}{p.lived < LOW_SAMPLE && <span className="muted small"> · only {p.lived} reviews</span>}</div>
            <button className="tc-bar" onClick={() => props.onEvidence(p.id, ct, 'neg')}>
              <span className="small">Complaints</span><span className="bar"><i style={{ width: Math.min(100, neg * 200) + '%', background: '#EF5A4A' }} /></span>
              <span className="small muted">{pct(neg)} · {Math.round(neg * p.lived)}</span></button>
            <button className="tc-bar" onClick={() => props.onEvidence(p.id, ct, 'pos')}>
              <span className="small">Praise</span><span className="bar"><i style={{ width: Math.min(100, pos * 200) + '%', background: '#5B7CFF' }} /></span>
              <span className="small muted">{pct(pos)} · {Math.round(pos * p.lived)}</span></button>
          </div>
        ))}
        <div className="small muted">Tap a bar to read those reviews.</div>
      </div>

      {props.server && !props.server.error && (props.server.key_differences?.length ?? 0) > 0 && (
        <div className="card">
          <div className="muted small">Key differences</div>
          <ul className="kd">{props.server.key_differences!.map((k) => <li key={k}>{k}</li>)}</ul>
          {props.server.complaint_quotes && Object.entries(props.server.complaint_quotes).map(([name, qs]) => (
            <div key={name} className="small"><b>{name}</b>{qs.map((q) => <div key={q} className="muted">{q}</div>)}</div>
          ))}
        </div>
      )}
    </>
  )
}

// ============================================================================ rent with unit-size tabs
function RentCard({ p, d }: { p: Place; d?: Detail }) {
  const sizes = BEDS.filter(([k]) => k !== 'any' && p.rent[k] != null)
  const range = (k: string) => {
    const lo = p.rent[k]!, hi = p.rentMax?.[k]
    if (hi != null) return hi > lo ? `${money(lo)}–${money(hi).slice(1)}` : money(lo)
    return d?.facts?.prices?.rent?.[BED_LABEL[k]] ?? 'from ' + money(lo)
  }
  return (
    <div className="card">
      <div className="card-head"><span className="muted small">{p.perBed ? 'Rent a month, per bed' : 'Rent a month'}</span>
        <span className="grow" />{p.fees ? <span className="small muted">+{money(p.fees)} required fees</span> : null}</div>
      {sizes.length === 0 ? <div className="small muted">No price listed. Check the official website.</div> : (
        <div className="rent-rows">
          {sizes.map(([k, t]) => (
            <div key={k} className="rr"><span>{t}</span><span className="rr-line" /><b>{range(k)}</b></div>
          ))}
        </div>
      )}
      {p.utilities && sizes.length > 0 && <div className="small muted">Some utilities are billed on top.</div>}
    </div>
  )
}

// ============================================================================ full page
function FullPage({ p, d, campus, mode, onClose, onEvidence }: {
  p: Place; d?: Detail; campus: Data['campus']; mode: Mode; onClose: () => void; onEvidence: (topic: string, pol: 'neg' | 'pos') => void
}) {
  const r = residentScore(p)
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', k)
    return () => window.removeEventListener('keydown', k)
  }, [])
  const topicRows = (rates: Record<string, number>) => Object.entries(rates).map(([t, v]) => ({ t, v, n: Math.round(v * p.lived) }))
    .filter((x) => x.n >= 1).sort((a, b) => b.v - a.v)
  const yesNo = (v: number | null) => (v === 1 ? 'Yes' : v === 0 ? 'Not listed' : 'No data')
  return (
    <div className="full" role="dialog" aria-label={p.name}>
      <div className="full-in">
        <button className="back" onClick={onClose}><Icon d={P.back} size={14} sw={2.4} />Back to map</button>
        <div className="full-head">
          <div className="grow"><h1>{p.name}</h1><div className="muted">{p.address}{p.mgmt ? ` · managed by ${p.mgmt}` : ''}{p.year ? ` · built ${p.year}` : ''}</div></div>
          <div className="full-score">
            <div className="big" style={{ color: ratingText(r) }}>{r != null ? r.toFixed(1) : '—'}</div>
            <div className="small muted">{r != null ? `residents, ${p.residentN} reviews` : 'too few resident reviews'}<br />Google {p.google?.toFixed(1) ?? '—'} ({p.googleN ?? 0})</div>
          </div>
        </div>
        {p.website && <div className="links"><a href={p.website} target="_blank" rel="noreferrer">Official website<Icon d={P.out} size={13} sw={2.2} /></a></div>}
        {d?.facts?.flags && d.facts.flags.length > 0 && <div className="flags">{d.facts.flags.map((f) => <span key={f} className="tag warn">{f}</span>)}</div>}

        <div className="full-grid">
          <section className="card">
            <h2>Rent {p.perBed ? <span className="muted small">per bed</span> : null}</h2>
            {Object.keys(p.rent).length === 0 && <div className="small muted">No price listed.</div>}
            <table className="tbl"><tbody>
              {Object.entries(BED_LABEL).filter(([b]) => p.rent[b] != null).map(([b, label]) => (
                <tr key={b}><td>{label}</td><td>from {money(p.rent[b])}</td><td className="muted small">{d?.facts?.prices?.rent?.[label] ?? ''}</td></tr>
              ))}
            </tbody></table>
            <div className="small muted">
              {p.fees ? `Required monthly fees ${money(p.fees)}. ` : p.fees === 0 ? 'No required monthly fees listed. ' : 'Fees not listed. '}
              {p.utilities ? 'Some utilities billed on top. ' : ''}{p.parking ? `Parking from ${money(p.parking)}/mo.` : ''}
            </div>
          </section>

          <section className="card">
            <h2>Getting to campus</h2>
            <table className="tbl"><thead><tr><th /><th>Walk</th><th>Bike</th><th>Bus</th></tr></thead><tbody>
              {DESTS.map((k) => (
                <tr key={k}><td>{campus[k].name}</td>
                  {(['walk', 'bike', 'transit'] as Mode[]).map((m) => <td key={m} className={m === mode ? 'hl' : ''}>{p.commute?.[k]?.[m] ?? '—'}<span className="muted small"> min</span></td>)}</tr>
              ))}
            </tbody></table>
            <div className="small muted">Walk and bike from the street network, bus from Google (weekday 8:30 am).</div>
          </section>

          <section className="card">
            <h2>Building</h2>
            <table className="tbl"><tbody>
              <tr><td>In-unit washer/dryer</td><td>{yesNo(p.wd)}</td></tr>
              <tr><td>Gym</td><td>{yesNo(p.gym)}</td></tr>
              <tr><td>Pool</td><td>{yesNo(p.pool)}</td></tr>
              <tr><td>Pets</td><td>{yesNo(p.pets)}</td></tr>
            </tbody></table>
          </section>

          <section className="card">
            <h2>Rating over time</h2>
            {!d && <div className="small muted">Loading…</div>}
            {d?.trend?.map((t) => <div key={t.period} className="small">{t.period}: {t.avg_stars}★ from {t.reviews} reviews</div>)}
            {p.shoutouts >= 5 && <div className="small muted">{p.shoutouts} Google reviews only thank a staff member. The resident score leaves them out.</div>}
          </section>

          {(['neg', 'pos'] as const).map((pol) => (
            <section key={pol} className="card">
              <h2>{pol === 'neg' ? 'What residents complain about' : 'What residents praise'} <span className="muted small">{p.lived} resident reviews</span></h2>
              {topicRows(pol === 'neg' ? p.neg : p.pos).map((x) => (
                <button key={x.t} className="topic-row" onClick={() => onEvidence(x.t, pol)}>
                  <span className="grow">{TOPICS[x.t]}<span className="bar"><i style={{ width: Math.min(100, x.v * 200) + '%', background: pol === 'neg' ? '#EF5A4A' : '#5B7CFF' }} /></span></span>
                  <span className="small muted">{pct(x.v)} · {x.n}</span>
                  <Icon d={P.chevron} size={14} color="#9CA3AF" />
                </button>
              ))}
            </section>
          ))}

          <section className="card wide">
            <h2>Nearby, within 2 km</h2>
            {!d && <div className="small muted">Loading…</div>}
            <div className="near-grid">
              {d?.nearby && Object.entries(d.nearby).map(([cat, v]) => (
                <div key={cat}>
                  <div className="near-cat"><img className="near-img sm" src={`/icons/${cat}-soft.webp`} alt="" />{CAT[cat]?.label} <span className="muted small">{v.total}</span></div>
                  {v.places.map((x, i) => <div key={i} className="small">{x.maps_uri ? <a href={x.maps_uri} target="_blank" rel="noreferrer">{x.name}</a> : x.name} <span className="muted">{Math.round(x.distance_m)} m{x.rating ? ' · ' + x.rating + '★' : ''}</span></div>)}
                </div>
              ))}
            </div>
          </section>
        </div>
        <div className="note">Prices checked {'2026-11-27'}. Review topics come from a classifier and can be wrong; tap a topic to read the reviews.</div>
      </div>
    </div>
  )
}
