// Formatting helpers shared across pages.

export function fmtTime(seconds, decimals = 1) {
  if (seconds == null || Number.isNaN(seconds)) return '–'
  const sign = seconds < 0 ? '-' : ''
  const s = Math.abs(seconds)
  const m = Math.floor(s / 60)
  const rest = (s - m * 60).toFixed(decimals).padStart(decimals ? decimals + 3 : 2, '0')
  return `${sign}${m}:${rest}`
}

export const fmtPct = (x) => (x == null ? '–' : `${Math.round(x * 100)}%`)
export const fmtSec = (x) => (x == null ? '–' : `${x.toFixed(1)}s`)
export const fmtNum = (x) => (x == null ? '–' : String(x))

export function periodAt(t, season) {
  const p = season?.periods.find((p) => t >= p.start && t < p.end)
  return p ? p.key : 'outside'
}

export function periodLabel(key, season) {
  return season?.periods.find((p) => p.key === key)?.label ?? (key === 'outside' ? 'Outside match' : key)
}

export function eventTypeMap(season) {
  return Object.fromEntries((season?.event_types ?? []).map((e) => [e.key, e]))
}

export function matchTitle(m) {
  return `${m.team_number} · ${m.match_label}`
}
