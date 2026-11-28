import { useRef, useState } from 'react'
import { eventTypeMap, fmtTime } from '../util.js'

/**
 * Match timeline: period bands, one marker per tagged action, and a playhead.
 * Times shown are MATCH time once the match start is set, otherwise video time.
 */
export default function Timeline({
  season, actions, offset, duration, currentTime, selectedId, onSeek, onSelect,
}) {
  const trackRef = useRef(null)
  const [hover, setHover] = useState(null)
  const types = eventTypeMap(season)
  const hasOffset = offset != null
  const matchLen = season.periods.at(-1).end

  // Domain in match time.
  const lo = hasOffset ? 0 : 0
  const hi = hasOffset
    ? matchLen
    : Math.max(duration || 0, ...actions.map((a) => a.video_time + 5), 30)
  const toMatch = (videoT) => (hasOffset ? videoT - offset : videoT)
  const toVideo = (matchT) => (hasOffset ? matchT + offset : matchT)
  const pct = (t) => `${((t - lo) / (hi - lo)) * 100}%`

  function handleClick(e) {
    if (!onSeek) return
    const rect = trackRef.current.getBoundingClientRect()
    const frac = Math.min(1, Math.max(0, (e.clientX - rect.left) / rect.width))
    onSeek(Math.max(0, toVideo(lo + frac * (hi - lo))))
  }

  const playMatchT = currentTime != null ? toMatch(currentTime) : null
  const ticks = hasOffset ? [0, ...season.periods.map((p) => p.end)] : [0, hi / 2, hi]

  return (
    <div className="timeline">
      <div className="timeline-wrap">
        <div className="timeline-track" ref={trackRef} onClick={handleClick}
          role="slider" aria-label="Match timeline" aria-valuemin={lo} aria-valuemax={hi}
          aria-valuenow={playMatchT ?? 0}>
          {hasOffset && season.periods.map((p) => (
            <div key={p.key} className={`timeline-band${p.active ? '' : ' inactive'}`}
              style={{ left: pct(p.start), width: `calc(${pct(p.end)} - ${pct(p.start)})` }}>
              {p.end - p.start >= 20 && <span>{p.label}</span>}
            </div>
          ))}
          {actions.map((a) => {
            const t = toMatch(a.video_time)
            if (t < lo || t > hi) return null
            const et = types[a.event_type]
            return (
              <div key={a.id}
                className={`timeline-marker${a.id === selectedId ? ' selected' : ''}`}
                style={{ left: pct(t), background: et?.color ?? '#888', opacity: a.confirmed ? 1 : 0.45 }}
                onClick={(e) => { e.stopPropagation(); onSelect?.(a.id); onSeek?.(a.video_time) }}
                onMouseEnter={() => setHover({ a, t })}
                onMouseLeave={() => setHover(null)}
                aria-label={`${et?.label ?? a.event_type} at ${fmtTime(t)}`} />
            )
          })}
          {playMatchT != null && playMatchT >= lo && playMatchT <= hi && (
            <div className="timeline-playhead" style={{ left: pct(playMatchT) }} />
          )}
        </div>
        {hover && (
          <div className="timeline-tip" style={{ left: pct(hover.t) }}>
            <strong>{types[hover.a.event_type]?.label ?? hover.a.event_type}</strong>{' '}
            <span className="mono">{fmtTime(hover.t)}</span>
            {hover.a.source === 'auto' && <span className="muted"> · auto</span>}
          </div>
        )}
      </div>
      <div className="timeline-axis">
        {ticks.map((t) => <span key={t} style={{ left: pct(t) }}>{fmtTime(t, 0)}</span>)}
      </div>
      {!hasOffset && (
        <div className="small muted" style={{ marginTop: 4 }}>
          Showing video time. Set the match start to split autonomous and TeleOp.
        </div>
      )}
    </div>
  )
}
