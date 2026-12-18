// Small shared UI pieces.
import { fmtPct, fmtSec, fmtNum } from '../util.js'

export function Tile({ label, value, sub }) {
  return (
    <div className="tile">
      <div className="tile-label">{label}</div>
      <div className="tile-value">{value}</div>
      {sub && <div className="tile-sub">{sub}</div>}
    </div>
  )
}

export function AllianceBadge({ alliance }) {
  return <span className={`badge ${alliance}`}>{alliance === 'red' ? 'Red' : 'Blue'}</span>
}

export function SourceBadge({ source, confirmed }) {
  if (source === 'auto') {
    return <span className="badge auto" title="Detected by the AI model">{confirmed ? 'AI ✓' : 'AI ?'}</span>
  }
  if (source === 'autopilot') {
    return <span className="badge auto" title="Detected and counted automatically; no person checked it">auto</span>
  }
  if (source === 'scoreboard') {
    return <span className="badge auto" title="Read from the livestream scoreboard">{confirmed ? 'board ✓' : 'board ?'}</span>
  }
  return <span className="badge manual" title="Tagged by a person">manual</span>
}

export function Warnings({ items }) {
  if (!items?.length) return null
  return (
    <div className="alert" role="status">
      <span className="alert-icon">!</span>
      <ul>{items.map((w) => <li key={w}>{w}</li>)}</ul>
    </div>
  )
}

export function ErrorBox({ error }) {
  if (!error) return null
  return <div className="alert error" role="alert"><span className="alert-icon">✕</span><div>{String(error.message || error)}</div></div>
}

export function Loading() {
  return <div className="empty">Loading…</div>
}

// The headline numbers for one match.
export function StatTiles({ stats, compact }) {
  if (!stats) return null
  const auto = stats.by_period.auto
  const teleop = stats.by_period.teleop
  return (
    <div className={`tiles${compact ? ' compact' : ''}`}>
      <Tile label="Scored / attempts" value={`${stats.overall.scored}/${stats.overall.attempts}`}
        sub={auto && teleop ? `Auto ${auto.scored} · TeleOp ${teleop.scored}` : null} />
      <Tile label="Success rate" value={fmtPct(stats.overall.success_rate)} />
      <Tile label="Median cycle (TeleOp)" value={fmtSec(teleop?.median_cycle_s)}
        sub={teleop?.fastest_cycle_s != null ? `Fastest ${fmtSec(teleop.fastest_cycle_s)}` : null} />
      {stats.tag_count > 0 && (
        <Tile label="Untagged time" value={fmtSec(stats.idle_total_s)}
          sub={stats.idle_pct != null ? `${fmtPct(stats.idle_pct)} of active time` : null} />
      )}
      {stats.overall.estimated_points != null && (
        <Tile label="Est. points" value={fmtNum(stats.overall.estimated_points)} />
      )}
    </div>
  )
}

// Shown when the recorder app noticed the phone moving during the match.
export function CaptureWarning({ match }) {
  if (!match?.camera_moved) return null
  return (
    <div className="alert" role="status">
      <span className="alert-icon">!</span>
      <div>The phone moved for about {Math.round(match.moved_seconds ?? 0)}s while recording. Tagging still works,
        but this video is a poor fit for automatic tracking or AI training data.</div>
    </div>
  )
}
