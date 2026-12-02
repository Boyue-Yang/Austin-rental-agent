export const P = {
  clock: 'M12 7v5l3 2M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z',
  pen: 'M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z',
  layers: 'M12 4l9 5-9 5-9-5zM3 14l9 5 9-5',
  home: 'M4 11l8-6 8 6v8a1 1 0 0 1-1 1h-4v-5H9v5H5a1 1 0 0 1-1-1z',
  send: 'M12 19V5M6 11l6-6 6 6',
  back: 'M15 18l-6-6 6-6',
  check: 'M5 12.5l4.5 4.5L19 7.5',
  plus: 'M12 5v14M5 12h14',
  x: 'M7 7l10 10M17 7L7 17',
  chat: 'M5 5h14a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H10l-5 4V6a1 1 0 0 1 1-1z',
  out: 'M8 16L16 8M10 8h6v6',
  compare: 'M4 5h6.5v14H4zM13.5 5H20v14h-6.5z',
  chevron: 'M9 6l6 6-6 6',
  bull: 'M3.5 5.5c0 3 2 4.5 5.5 4.5M20.5 5.5c0 3-2 4.5-5.5 4.5M9 10h6l-.6 5.5a2.4 2.4 0 0 1-4.8 0z',
  cafe: 'M5 9h11v5a5 5 0 0 1-5 5h-1a5 5 0 0 1-5-5zM16 10h1.5a2.5 2.5 0 0 1 0 5H16M8 3v3M12 3v3',
  restaurant: 'M7 3v8M5 3v5a2 2 0 0 0 4 0V3M7 11v10M17 21V3c-2 1-3 4-3 8h3',
  chinese_restaurant: 'M4 11h16a8 8 0 0 1-16 0zM9 7l8-4M11 8l9-3',
  grocery: 'M3 4h2l2.5 11h10L20 7H6.2M9 20a1 1 0 1 0 0-2 1 1 0 0 0 0 2zM17 20a1 1 0 1 0 0-2 1 1 0 0 0 0 2z',
  entertainment: 'M8 21h8M12 15v6M5 3h14l-7 9z',
  page: 'M7 3h7l5 5v12a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1zM14 3v5h5M9 13h6M9 17h6',
  route: 'M6 22a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM18 8a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM9 19h8.5a3.5 3.5 0 0 0 0-7h-11a3.5 3.5 0 0 1 0-7H15',
  globe: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM3 12h18M12 3c2.5 2.6 3.8 5.6 3.8 9s-1.3 6.4-3.8 9c-2.5-2.6-3.8-5.6-3.8-9S9.5 5.6 12 3z',
  walk: 'M13 5a1 1 0 1 0 0-2 1 1 0 0 0 0 2zM7 21l3-4M16 21l-2-4-3-3 1-6M6 12l2-3 4-1 3 3 3 1',
  bike: 'M5.5 21a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7zM18.5 21a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7zM15 5a1 1 0 1 0 0-2 1 1 0 0 0 0 2zM12 17.5V14l-3-3 4-3 2 3h2',
  bus: 'M6 19a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM18 19a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM4 17H2V6a1 1 0 0 1 1-1h14a5 7 0 0 1 5 7v5h-2M16 17H8M16 5l1.5 7H22M2 10h15M7 5v5M12 5v5',
  bed: 'M7 11a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM22 17v-3H2M2 6v11M12 14h10v-2a3 3 0 0 0-3-3h-7z',
  caret: 'M6 9l6 6 6-6',
  spark: 'M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5L18 18M6 18l2.5-2.5M15.5 8.5L18 6',
}

export function Icon({ d, size = 16, sw = 2, color = 'currentColor' }: { d: string; size?: number; sw?: number; color?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke={color} strokeWidth={sw}
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={d} />
    </svg>
  )
}

export const CAT: Record<string, { label: string; color: string }> = {
  cafe: { label: 'Coffee', color: '#B7791F' },
  restaurant: { label: 'Food', color: '#E0603A' },
  chinese_restaurant: { label: 'Chinese food', color: '#C2321C' },
  grocery: { label: 'Groceries', color: '#2E9E6A' },
  entertainment: { label: 'Bars & fun', color: '#7C5CC4' },
}
