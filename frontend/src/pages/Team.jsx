import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api } from '../api.js'
import { TrendChart } from '../components/Charts.jsx'
import { ErrorBox, Loading, Tile } from '../components/common.jsx'
import { fmtPct, fmtSec } from '../util.js'

function spread(c, fmt) {
  if (!c) return { value: '–', sub: 'needs 2+ tagged matches' }
  return { value: fmt(c.mean), sub: `±${fmt(c.std)} across ${c.n} matches` }
}

export default function Team() {
  const { number } = useParams()
  const navigate = useNavigate()
  const [summary, setSummary] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    setSummary(null)
    api.teamSummary(number).then(setSummary).catch(setError)
  }, [number])

  if (error) return <ErrorBox error={error} />
  if (!summary) return <Loading />

  const tagged = summary.matches.filter((m) => m.tag_count > 0)
  const data = tagged.map((m) => ({
    label: m.match_label, auto: m.auto_scored, teleop: m.teleop_scored, cycle: m.median_cycle_s,
    success: m.success_rate != null ? Math.round(m.success_rate * 100) : null,
  }))
  const c = summary.consistency
  const scored = spread(c.scored, (x) => x.toFixed(1))
  const success = spread(c.success_rate, fmtPct)
  const cycle = spread(c.median_cycle_s, fmtSec)

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Team {summary.team.number}{summary.team.name ? ` · ${summary.team.name}` : ''}</h1>
          <div className="sub">{summary.matches.length} matches recorded, {tagged.length} tagged. Trends use tagged matches only.</div>
        </div>
        <Link to="/matches/new" className="btn btn-primary">New match</Link>
      </div>

      <div className="tiles" style={{ marginBottom: 16 }}>
        <Tile label="Avg scored per match" value={scored.value} sub={scored.sub} />
        <Tile label="Avg success rate" value={success.value} sub={success.sub} />
        <Tile label="Avg median cycle (TeleOp)" value={cycle.value} sub={cycle.sub} />
      </div>

      {tagged.length >= 2 ? (
        <div className="grid grid-2" style={{ marginBottom: 16 }}>
          <div className="panel" style={{ marginTop: 0 }}>
            <div className="panel-head"><h2>Scored per match</h2></div>
            <TrendChart data={data} series={[
              { key: 'auto', name: 'Autonomous', color: 'var(--series-2)' },
              { key: 'teleop', name: 'TeleOp', color: 'var(--series-1)' },
            ]} />
          </div>
          <div className="panel" style={{ marginTop: 0 }}>
            <div className="panel-head"><h2>Median TeleOp cycle</h2><span className="small muted">lower is faster</span></div>
            <TrendChart data={data} unit="s" series={[{ key: 'cycle', name: 'Median cycle', color: 'var(--series-1)' }]} />
          </div>
        </div>
      ) : (
        <div className="panel small muted" style={{ marginBottom: 16 }}>Tag at least two matches to see trends.</div>
      )}

      <div className="panel">
        <div className="panel-head"><h2>Matches</h2></div>
        <table className="data">
          <thead>
            <tr><th>Match</th><th>Competition</th><th className="r">Tags</th><th className="r">Auto</th>
              <th className="r">TeleOp</th><th className="r">Success</th><th className="r">Median cycle</th>
              <th className="r">Untagged</th></tr>
          </thead>
          <tbody>
            {summary.matches.map((m) => (
              <tr key={m.match_id} className="clickable" onClick={() => navigate(`/matches/${m.match_id}/report`)}>
                <td><strong>{m.match_label}</strong></td>
                <td className="muted">{m.competition || '–'}</td>
                <td className="r">{m.tag_count}</td>
                <td className="r">{m.auto_scored ?? '–'}</td>
                <td className="r">{m.teleop_scored ?? '–'}</td>
                <td className="r">{fmtPct(m.success_rate)}</td>
                <td className="r">{fmtSec(m.median_cycle_s)}</td>
                <td className="r">{fmtSec(m.idle_total_s)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  )
}
