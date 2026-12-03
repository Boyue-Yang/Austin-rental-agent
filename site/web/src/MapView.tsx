import { useEffect, useRef, useState } from 'react'
import maplibregl, { Map as MLMap, Marker } from 'maplibre-gl'
import { Campus, Place, Mode, rentFor, ratingColor, residentScore, costColor, commColor, distKm } from './data'
import { P } from './icons'

export type Poi = { lat: number; lng: number; cat: string; name: string; url: string | null; sub: string }
export type Route = { coords: [number, number][]; key: string } | null

export type Pill = {
  id: string; lat: number; lng: number; label: string; score: string; scoreColor: string; dot: string
  google: string | null; googleHot: boolean; selected: boolean
  /** key markers keep full size at every zoom; the rest shrink and hide when zoomed out */
  key: boolean
}

type Props = {
  places: Place[]; campus: Campus; colorBy: 'rating' | 'rent' | 'commute'; dest: string; mode: Mode; bed: string
  basemap: string; pills: Pill[]; pois: Poi[]; route: Route; fitIds: string[]; fitKey: string; fitDest?: boolean; leftInset: number; onPick: (id: string) => void
}

export const BASEMAPS: { id: string; name: string; url: string; swatch: string[] }[] = [
  { id: 'light', name: 'Light', url: 'https://basemaps.cartocdn.com/gl/positron-gl-style/style.json', swatch: ['#F2F2F0', '#D4DADC', '#FFFFFF'] },
  { id: 'voyager', name: 'Voyager', url: 'https://basemaps.cartocdn.com/gl/voyager-gl-style/style.json', swatch: ['#F3EEE6', '#AAD3DF', '#D8E8C8'] },
  { id: 'liberty', name: 'Streets', url: 'https://tiles.openfreemap.org/styles/liberty', swatch: ['#F8F4F0', '#A0C8F0', '#FCD6A4'] },
  { id: 'bright', name: 'Bright', url: 'https://tiles.openfreemap.org/styles/bright', swatch: ['#F8F4F0', '#A0CFDF', '#E8E0A0'] },
  { id: 'dark', name: 'Dark', url: 'https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json', swatch: ['#1E1F22', '#2E3238', '#4A4E55'] },
]
const styleUrl = (id: string) => (BASEMAPS.find((b) => b.id === id) ?? BASEMAPS[0]).url
const HOLLOW = '#FFFFFF'
const FALLBACK: maplibregl.StyleSpecification = { version: 8, sources: {}, layers: [{ id: 'bg', type: 'background', paint: { 'background-color': '#EFF0EE' } }] }

function dotColor(p: Place, colorBy: Props['colorBy'], dest: string, mode: Mode, bed: string) {
  if (colorBy === 'rent') return costColor(rentFor(p, bed))
  if (colorBy === 'commute') return commColor(p.commute?.[dest]?.[mode])
  return ratingColor(residentScore(p))
}

function features(places: Place[], colorBy: Props['colorBy'], dest: string, mode: Mode, bed: string) {
  return {
    type: 'FeatureCollection' as const,
    features: places.map((p) => {
      const c = dotColor(p, colorBy, dest, mode, bed)
      return {
        type: 'Feature' as const, geometry: { type: 'Point' as const, coordinates: [p.lng, p.lat] },
        properties: { id: p.id, color: c ?? HOLLOW, stroke: c ? '#FFFFFF' : '#AEB5BF', sw: c ? 1 : 1.5 },
      }
    }),
  }
}

function routeData(r: Route) {
  return { type: 'FeatureCollection' as const, features: r && r.coords.length > 1
    ? [{ type: 'Feature' as const, properties: {}, geometry: { type: 'LineString' as const, coordinates: r.coords } }] : [] }
}

function svg(d: string, size: number, color: string, sw = 2.4) {
  return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="${color}" stroke-width="${sw}" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${d}"/></svg>`
}

function esc(s: string) {
  return s.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]!))
}

/** fitBounds without the padding an earlier easeTo left on the map (the two add up, and too much padding makes fitBounds do nothing) */
function median(xs: number[]) {
  const s = [...xs].sort((a, b) => a - b), k = s.length >> 1
  return s.length % 2 ? s[k] : (s[k - 1] + s[k]) / 2
}

function fitB(m: MLMap, b: maplibregl.LngLatBounds, o: maplibregl.FitBoundsOptions) {
  m.setPadding({ top: 0, bottom: 0, left: 0, right: 0 })
  m.fitBounds(b, o)
}

export default function MapView(props: Props) {
  const box = useRef<HTMLDivElement>(null)
  const map = useRef<MLMap | null>(null)
  const ready = useRef(false)
  const pillMarkers = useRef<Marker[]>([])
  const poiMarkers = useRef<Marker[]>([])
  const campusEls = useRef<Record<string, HTMLElement>>({})
  const routePlace = useRef('')
  // shown when the route of the open place does not fit in the current view
  const [routeOff, setRouteOff] = useState(false)
  const latest = useRef(props)
  latest.current = props

  useEffect(() => {
    let m: MLMap | null = null
    let dead = false
    // the basemap is optional: if its host is unreachable the dots still draw on a plain background
    fetch(styleUrl(latest.current.basemap)).then((r) => (r.ok ? r.json() : Promise.reject())).catch(() => FALLBACK).then((style) => {
      if (!dead) m = init(style)
    })
    return () => { dead = true; m?.remove() }
  }, [])

  function init(style: maplibregl.StyleSpecification | string) {
    const m = new maplibregl.Map({
      container: box.current!, style, center: [-97.7405, 30.2905], zoom: 13.4, attributionControl: { compact: true },
    })
    map.current = m
    m.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'bottom-right')
    // our layers sit on top of whichever basemap is loaded; a basemap switch drops them, so add them again
    m.on('style.load', () => addOverlays(m))
    // marker density follows zoom: see .z-* rules in styles.css
    const zoomClass = () => {
      const z = m.getZoom(), el = box.current
      if (!el) return
      el.classList.toggle('z-far', z < 13.2)
      el.classList.toggle('z-mid', z >= 13.2 && z < 14.5)
      el.classList.toggle('z-poi', z >= 14.5)
      el.style.setProperty('--mk', String(Math.max(0.7, Math.min(1, 0.7 + (z - 13.2) * 0.23))))
    }
    m.on('zoom', zoomClass)
    m.on('moveend', () => checkRoute())
    zoomClass()
    m.on('load', () => {
      m.on('click', 'places', (e) => {
        const id = e.features?.[0]?.properties?.id
        if (id) latest.current.onPick(String(id))
      })
      m.on('mouseenter', 'places', () => (m.getCanvas().style.cursor = 'pointer'))
      m.on('mouseleave', 'places', () => (m.getCanvas().style.cursor = ''))
      Object.entries(latest.current.campus).forEach(([k, c]) => {
        const el = document.createElement('div')
        el.className = 'campus' + (k === latest.current.dest ? ' dest' : '')
        campusEls.current[k] = el
        el.innerHTML = `<span class="campus-dot">${svg(P.bull, 14, '#FFFFFF')}</span><span class="campus-label">${esc(c.name)}</span>`
        new maplibregl.Marker({ element: el, anchor: 'left', offset: [-11, 0] }).setLngLat([c.lng, c.lat]).addTo(m)
      })
      addOverlays(m)
      ready.current = true
      window.dispatchEvent(new Event('map-ready'))
      drawPills(); drawPois(); setRoute()
      const { fitIds } = latest.current
      if (fitIds.length) fitTo(fitIds)
    })
    return m
  }

  function addOverlays(m: MLMap) {
    const { places, colorBy, dest, mode, bed } = latest.current
    if (m.getSource('places')) return
    m.addSource('route', { type: 'geojson', data: routeData(null) })
    m.addLayer({ id: 'route-casing', type: 'line', source: 'route', layout: { 'line-cap': 'round', 'line-join': 'round' },
      paint: { 'line-color': '#FFFFFF', 'line-width': 8, 'line-opacity': 0.9 } })
    m.addLayer({ id: 'route', type: 'line', source: 'route', layout: { 'line-cap': 'round', 'line-join': 'round' },
      paint: { 'line-color': '#3D5BE0', 'line-width': 4 } })
    m.addSource('places', { type: 'geojson', data: features(places, colorBy, dest, mode, bed) })
    m.addLayer({
      id: 'places', type: 'circle', source: 'places',
      paint: {
        'circle-radius': ['interpolate', ['linear'], ['zoom'], 11, 3, 14, 5.5, 16, 8],
        'circle-color': ['get', 'color'], 'circle-stroke-color': ['get', 'stroke'],
        'circle-stroke-width': ['get', 'sw'], 'circle-opacity': 0.95,
      },
    })
    setRoute(false)
  }

  // recolor dots
  useEffect(() => {
    const m = map.current
    if (!m || !ready.current) return
    const src = m.getSource('places') as maplibregl.GeoJSONSource | undefined
    src?.setData(features(props.places, props.colorBy, props.dest, props.mode, props.bed))
  }, [props.places, props.colorBy, props.dest, props.mode, props.bed])

  useEffect(() => {
    Object.entries(campusEls.current).forEach(([k, el]) => el.classList.toggle('dest', k === props.dest))
  }, [props.dest])

  function drawPills() {
    const m = map.current
    if (!m) return
    pillSig.current = JSON.stringify(latest.current.pills)
    pillMarkers.current.forEach((mk) => mk.remove())
    pillMarkers.current = latest.current.pills.map((p) => {
      const el = document.createElement('div')
      el.className = 'pill-wrap' + (p.selected ? ' sel' : '') + (p.key ? ' key' : '')
      el.innerHTML =
        (p.selected ? `<span class="pill-anchor" style="background:${p.dot};box-shadow:0 0 0 7px ${p.dot}38, 0 1px 4px rgba(15,23,42,.25)"></span>` : '') +
        `<button class="pill" aria-label="${esc(p.label || 'place')}">` +
        `<span class="pill-dot" style="background:${p.dot}"></span>` +
        (p.label ? `<span>${esc(p.label)}</span>` : '') +
        `<b style="color:${p.scoreColor}">${esc(p.score)}</b>` +
        (p.google ? `<span class="pill-g${p.googleHot ? ' hot' : ''}">${esc(p.google)}</span>` : '') +
        (p.selected ? '<span class="pill-tail"></span>' : '') + `</button>`
      el.querySelector('button')!.addEventListener('click', (e) => { e.stopPropagation(); latest.current.onPick(p.id) })
      return new maplibregl.Marker({ element: el, anchor: 'center' }).setLngLat([p.lng, p.lat]).addTo(m)
    })
  }

  // App rebuilds the pills array on every render (each keystroke, each streamed answer line); only redraw the
  // markers when what they show actually changed, otherwise every render tore down and rebuilt them all
  const pillSig = useRef('')
  useEffect(() => {
    const sig = JSON.stringify(props.pills)
    if (!ready.current || sig === pillSig.current) return
    drawPills()
  }, [props.pills])

  function drawPois() {
    const m = map.current
    if (!m) return
    poiMarkers.current.forEach((mk) => mk.remove())
    poiMarkers.current = latest.current.pois.map((p) => {
      const el = document.createElement(p.url ? 'a' : 'div')
      el.className = 'poi'
      if (p.url) { (el as HTMLAnchorElement).href = p.url; (el as HTMLAnchorElement).target = '_blank'; (el as HTMLAnchorElement).rel = 'noreferrer' }
      el.setAttribute('aria-label', `${p.name}, ${p.sub}`)
      el.innerHTML = `<img src="/icons/${esc(p.cat)}.webp" alt="" draggable="false"><span class="poi-label"><b>${esc(p.name)}</b><span>${esc(p.sub)}</span></span>`
      return new maplibregl.Marker({ element: el, anchor: 'center' }).setLngLat([p.lng, p.lat]).addTo(m)
    })
  }
  useEffect(() => { if (ready.current) drawPois() }, [props.pois])

  function routeBounds() {
    const r = latest.current.route
    if (!r || r.coords.length < 2) return null
    const b = new maplibregl.LngLatBounds()
    r.coords.forEach((c) => b.extend(c))
    return b
  }
  function inView(b: maplibregl.LngLatBounds) {
    const v = map.current!.getBounds()
    return v.contains(b.getSouthWest()) && v.contains(b.getNorthEast())
  }
  function checkRoute() {
    const b = map.current && routeBounds()
    setRouteOff(!!b && !inView(b))
  }
  function fitRoute() {
    const m = map.current, b = routeBounds()
    if (!m || !b) return
    const pad = { top: 110, bottom: 110, left: latest.current.leftInset + 70, right: 220 }
    fitB(m, b, { padding: pad, maxZoom: 16, duration: 700 })
  }

  function setRoute(fit = true) {
    const m = map.current
    if (!m) return
    const src = m.getSource('route') as maplibregl.GeoJSONSource | undefined
    const r = latest.current.route
    src?.setData(routeData(r))
    const pid = r?.key.match(/^P\d+/)?.[0] ?? ''
    const samePlace = pid === routePlace.current
    routePlace.current = pid
    // a newly opened place keeps the frame chosen when it opened; switching walk/bike or the
    // destination on the same place refits only when the new route leaves the view
    if (fit && samePlace && r && r.coords.length > 1) {
      const b = routeBounds()
      if (b && !inView(b)) fitRoute()
    }
    checkRoute()
  }
  useEffect(() => { if (ready.current) setRoute() }, [props.route?.key])

  // switch basemap
  const shownStyle = useRef('')
  useEffect(() => {
    const m = map.current
    if (!m || !ready.current) { shownStyle.current = props.basemap; return }
    if (shownStyle.current === props.basemap) return
    shownStyle.current = props.basemap
    m.setStyle(styleUrl(props.basemap), { diff: false })
  }, [props.basemap])

  // fit to the places an answer or a selection is about
  useEffect(() => { if (ready.current && props.fitIds.length) fitTo(props.fitIds) }, [props.fitKey])

  function fitTo(ids: string[]) {
    const m = map.current
    if (!m) return
    const { places, leftInset } = latest.current
    const pts = ids.map((id) => places.find((p) => p.id === id)).filter(Boolean) as Place[]
    if (!pts.length) return
    const pad = { top: 90, bottom: 90, left: leftInset + 60, right: 220 }
    const d = latest.current.campus[latest.current.dest]
    if (pts.length === 1 && latest.current.fitDest && d && distKm(pts[0], d) <= 1.5) {
      // opening a place: frame the place and the campus building it is measured to, in one move
      const b = new maplibregl.LngLatBounds([pts[0].lng, pts[0].lat], [pts[0].lng, pts[0].lat])
      b.extend([d.lng, d.lat])
      fitB(m, b, { padding: pad, maxZoom: 16, duration: 700 })
    } else if (pts.length === 1 && latest.current.fitDest) {
      // far from campus: show the place's own neighbourhood; the route button frames the whole trip
      m.easeTo({ center: [pts[0].lng, pts[0].lat], zoom: 15, padding: pad, duration: 700 })
    } else if (pts.length === 1) {
      m.easeTo({ center: [pts[0].lng, pts[0].lat], zoom: Math.max(m.getZoom(), 14.5), padding: pad, duration: 700 })
    } else {
      // several places: frame the main cluster. A place far from the others (another part of town)
      // would zoom the map out to the whole city, so it is left out of the frame (it stays on the map),
      // and the frame never goes wider than zoom 13
      const mid = { lat: median(pts.map((p) => p.lat)), lng: median(pts.map((p) => p.lng)) }
      const core = pts.filter((p) => distKm(p, mid) <= 2.5)
      const b = new maplibregl.LngLatBounds()
      if (core.length >= 2) {
        core.forEach((p) => b.extend([p.lng, p.lat]))
        m.setPadding({ top: 0, bottom: 0, left: 0, right: 0 })
        const cam = m.cameraForBounds(b, { padding: pad, maxZoom: 15 })
        if (!cam) return
        m.easeTo({ ...cam, zoom: Math.max(13, cam.zoom ?? 13), duration: 700 })
      } else {
        // no cluster (e.g. two places across town): show them all, however wide that is
        pts.forEach((p) => b.extend([p.lng, p.lat]))
        fitB(m, b, { padding: pad, maxZoom: 15, duration: 700 })
      }
    }
  }

  const destName = props.campus[props.dest]?.name ?? 'campus'
  return <>
    <div ref={box} className="map" />
    {routeOff && props.route && <button className="route-btn" onClick={fitRoute}>See route to {destName}</button>}
  </>
}
