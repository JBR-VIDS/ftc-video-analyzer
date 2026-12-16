import { useEffect, useState } from 'react'
import { api } from '../api.js'
import { fmtTime } from '../util.js'
import { Warnings } from './common.jsx'

const METHOD = {
  manual: 'set by a person',
  audio: 'found from the field sounds',
  motion: 'guessed from when the robots started moving (low confidence)',
}

// Runs by itself when a video is uploaded; this panel only shows what it found.
export default function AnalysisPanel({ matchId, onChange, matchLength = 158 }) {
  const [a, setA] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    let stop = false
    let timer
    const load = async () => {
      try {
        const next = await api.analysis(matchId)
        if (stop) return
        setA((prev) => {
          if (prev && (prev.status === 'queued' || prev.status === 'running') && next.status === 'done') onChange?.()
          return next
        })
        if (next.status === 'queued' || next.status === 'running') timer = setTimeout(load, 2000)
      } catch (e) { if (!stop) setError(e) }
    }
    load()
    return () => { stop = true; clearTimeout(timer) }
  }, [matchId])

  if (error) return <div className="panel"><div className="muted">Analysis status unavailable: {String(error.message || error)}</div></div>
  if (!a) return null
  const rerun = async () => { await api.analyze(matchId); setA({ ...a, status: 'queued', stage: 'waiting' }); window.setTimeout(() => api.analysis(matchId).then(setA), 500) }
  const r = a.result

  return (
    <div className="panel" style={{ marginTop: 16 }}>
      <div className="panel-head">
        <h2>Automatic analysis</h2>
        <button className="btn btn-sm no-print" onClick={rerun} disabled={a.status === 'running' || a.status === 'queued'}>Re-run</button>
      </div>
      {!a.status && <div className="muted">Not analyzed yet: it starts by itself once a video is uploaded.</div>}
      {(a.status === 'queued' || a.status === 'running') && (
        <div className="muted">⏳ {a.status === 'queued' ? 'Waiting in line…' : `Working: ${a.stage}…`}</div>
      )}
      {a.status === 'failed' && <div className="alert error"><span className="alert-icon">✕</span><div>Analysis failed: {a.error}</div></div>}
      {a.status === 'done' && r && (
        <>
          <Warnings items={r.warnings} />
          <table className="data" style={{ marginTop: 8 }}>
            <tbody>
              <tr><td>Match start</td><td>
                {r.timing?.start != null || a.start_source
                  ? <><b>{fmtTime(r.timing.start)}</b> into the video <span className="muted">· {METHOD[r.timing.method] || r.timing.method}
                    {r.timing.matched ? ` · ${r.timing.matched} of ${r.timing.of} field sounds matched` : ''}</span></>
                  : <span style={{ color: 'var(--warning)' }}>Not found{r.timing?.audio ? ` (${r.timing.audio})` : ''}</span>}
              </td></tr>
              <tr><td>Scores</td><td><Scores s={r.scores} /></td></tr>
              {r.activity?.quiet_total_s != null && (
                <tr><td>Field quiet</td><td>{r.activity.quiet_total_s}s in {r.activity.quiet_gaps.length} stretch(es)
                  <span className="muted"> · nothing moving anywhere on the field, not one robot's idle time</span></td></tr>
              )}
            </tbody>
          </table>
          {r.activity && <ActivityChart act={r.activity} start={r.timing?.start} length={matchLength} />}
          {r.activity && <Heatmap act={r.activity} />}
        </>
      )}
    </div>
  )
}

function Scores({ s }) {
  if (!s) return '–'
  if (s.source === 'model') {
    return <>{s.accepted} counted automatically{s.suggested_only > 0 && <span className="muted"> · {s.suggested_only} low-confidence suggestion(s) not counted</span>}</>
  }
  if (s.source === 'scoreboard') {
    const f = s.alliance_scores
    return <>Final alliance scores read from the stream: <b style={{ color: 'var(--red, #e24d4d)' }}>Red {f.red.final ?? '?'}</b> · <b style={{ color: 'var(--accent)' }}>Blue {f.blue.final ?? '?'}</b>
      <div className="muted small">{s.note}</div></>
  }
  return <span className="muted">{s.reason}</span>
}

function ActivityChart({ act, start, length }) {
  const W = 600, H = 70
  const max = Math.max(...act.activity, 1e-6)
  const pts = act.activity.map((v, i) => `${(i / (act.activity.length - 1)) * W},${H - (v / max) * (H - 4) - 2}`).join(' ')
  const x = (t) => (t / act.duration_s) * W
  return (
    <div style={{ marginTop: 12 }}>
      <div className="small muted">Field activity over the recording (robots and balls moving)</div>
      <svg viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', height: 80 }} role="img" aria-label="Field activity over time">
        {start != null && <rect x={x(start)} y="0" width={Math.max(0, x(start + length) - x(start))} height={H} fill="var(--accent)" opacity="0.08" />}
        <polyline points={pts} fill="none" stroke="var(--accent)" strokeWidth="1.5" />
        {start != null && <line x1={x(start)} x2={x(start)} y1="0" y2={H} stroke="var(--good)" strokeWidth="1.5" />}
      </svg>
    </div>
  )
}

function Heatmap({ act }) {
  const [gw, gh] = act.heatmap_size
  return (
    <div style={{ marginTop: 12 }}>
      <div className="small muted">Where things moved (brighter = more time). Matches your camera view of the field.</div>
      <div style={{ display: 'grid', gridTemplateColumns: `repeat(${gw}, 1fr)`, gap: 1, maxWidth: 480, marginTop: 4 }}
        role="img" aria-label="Movement heatmap">
        {act.heatmap.flat().map((v, i) => (
          <div key={i} style={{ aspectRatio: '16 / 9', background: 'var(--accent)', opacity: 0.08 + 0.92 * v, borderRadius: 2 }} />
        ))}
      </div>
    </div>
  )
}
