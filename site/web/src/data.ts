// Types and helpers for the static data (public/data/places.json, made by site/export_data.py)

export type Mode = 'walk' | 'bike' | 'transit'
export type Commute = Record<string, Partial<Record<Mode, number>>>
export type Place = {
  id: string; name: string; address: string; zip: string; lat: number; lng: number
  google: number | null; googleN: number | null; resident: number | null; residentN: number; shoutouts: number
  lived: number; rentMin: number | null; rent: Record<string, number>; rentMax?: Record<string, number>; perBed: boolean
  fees: number | null; utilities: boolean; parking: number | null
  wd: number | null; gym: number | null; pool: number | null; pets: number | null
  year: number | null; mgmt: string | null; website: string | null; acUrl: string | null; placeId: string
  commute: Commute; neg: Record<string, number>; pos: Record<string, number>
  years?: [number, number, number][] // resident stars by year: [year, average, reviews]
  yearsAll?: [number, number, number][] // all Google reviews by year (thank-yous, tours included), same shape
}
export type Campus = Record<string, { name: string; lat: number; lng: number }>
export type Data = { campus: Campus; priceDate: string; reviewsNewest?: string; places: Place[] }

export const TOPICS: Record<string, string> = {
  maintenance_repairs: 'Maintenance', unit_facilities: 'AC & appliances', elevators_access: 'Elevators & access',
  pests_mold: 'Pests & mold', noise: 'Noise', cleanliness: 'Cleanliness', safety_security: 'Safety & packages',
  parking: 'Parking', staff_management: 'Management', leasing_process: 'Leasing', fees_deposit: 'Fees & deposit',
  amenities: 'Amenities', unit_building: 'Unit & building', location: 'Location',
}
export const TOPIC_BY_LABEL: Record<string, string> = {  // labels the agent tools use -> codes
  'Maintenance & repairs': 'maintenance_repairs', 'In-unit appliances & internet': 'unit_facilities',
  'Elevators & building access': 'elevators_access', 'Pests & mold': 'pests_mold', Noise: 'noise',
  Cleanliness: 'cleanliness', 'Safety & security (incl. packages)': 'safety_security', Parking: 'parking',
  'Staff & management': 'staff_management', 'Leasing process': 'leasing_process', 'Fees & deposit': 'fees_deposit',
  Amenities: 'amenities', 'Unit & building': 'unit_building', Location: 'location',
}
export const DEST_ORDER = ['gdc', 'tower', 'engineering', 'pcl', 'dell_med', 'moody', 'law']
export const MIN_REVIEWS = 10  // fewer resident reviews than this: no resident score shown
export const LOW_SAMPLE = 30

export const ratingColor = (v: number | null | undefined) =>
  v == null ? null : v >= 4 ? '#5B7CFF' : v < 3 ? '#EF5A4A' : '#F4B740'
export const ratingText = (v: number | null | undefined) =>
  v == null ? '#6B7280' : v >= 4 ? '#3D5BE0' : v < 3 ? '#C2321C' : '#A86A0C'
export const COST = ['#FCEFD6', '#F7D59A', '#EFB061', '#DB8936', '#A9601F']
export const COMM = ['#2C40B3', '#5B7CFF', '#ADBDFF', '#DDE4FF', '#E4E7EA']
export const costColor = (v: number | null) =>
  v == null ? null : COST[v < 900 ? 0 : v < 1200 ? 1 : v < 1600 ? 2 : v < 2200 ? 3 : 4]
export const commColor = (v: number | undefined) =>
  v == null ? null : COMM[v <= 5 ? 0 : v <= 10 ? 1 : v <= 15 ? 2 : v <= 20 ? 3 : 4]

export const residentScore = (p: Place) => (p.residentN >= MIN_REVIEWS ? p.resident : null)
export const short = (name: string) =>
  name.replace(/\b(Apartments?|Apts|Austin|Student Living|Residences?)\b/gi, '').replace(/\s+/g, ' ').replace(/[\s,·-]+$/, '').trim() || name
export const money = (v: number | null | undefined) => (v == null ? '—' : '$' + Math.round(v).toLocaleString('en-US'))
export const pct = (v: number | null | undefined) => (v == null ? '—' : Math.round(v * 100) + '%')

export function distKm(a: { lat: number; lng: number }, b: { lat: number; lng: number }) {
  const R = 6371, dLat = ((b.lat - a.lat) * Math.PI) / 180, dLng = ((b.lng - a.lng) * Math.PI) / 180
  const x = Math.sin(dLat / 2) ** 2 + Math.cos((a.lat * Math.PI) / 180) * Math.cos((b.lat * Math.PI) / 180) * Math.sin(dLng / 2) ** 2
  return 2 * R * Math.asin(Math.sqrt(x))
}

export const BED_LABEL: Record<string, string> = { studio: 'Studio', '1b': '1 bed', '2b': '2 beds', '3b': '3 beds', '4b_plus': '4+ beds' }

export const gmapsDir = (p: Place, to: { lat: number; lng: number }, mode: Mode) =>
  `https://www.google.com/maps/dir/?api=1&origin=${p.lat},${p.lng}&destination=${to.lat},${to.lng}&travelmode=${mode === 'bike' ? 'bicycling' : mode === 'walk' ? 'walking' : 'transit'}`

export const rentFor = (p: Place, bed: string) => (bed === 'any' ? p.rentMin : p.rent[bed] ?? null)

// The agent API. Same origin when served by site/server.py; on Vercel set VITE_API_BASE to the backend URL.
const API_BASE = (import.meta.env.VITE_API_BASE as string | undefined)?.replace(/\/$/, '') ?? ''
const SID = (() => {
  try {
    let s = localStorage.getItem('ri_session')
    if (!s) { s = Math.random().toString(36).slice(2) + Date.now().toString(36); localStorage.setItem('ri_session', s) }
    return s
  } catch { return Math.random().toString(36).slice(2) }
})()
export const api = (path: string, init: RequestInit = {}) =>
  fetch(API_BASE + path, { ...init, headers: { ...(init.headers as Record<string, string> | undefined), 'X-Session': SID } })
